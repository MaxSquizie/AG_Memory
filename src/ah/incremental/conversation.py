from ah.formalizer.write_permissions import _REVISION
from copy import deepcopy
from dataclasses import asdict, replace

from ah.formalizer.canonical_ledger import digest
from ah.formalizer.partial_readings import SupportedDomain
from ah.formalizer.addressing import resolve_observation, source_tag
from ah.formalizer.decision_index import probe_record

from .dialogue import Turn

KIND = "INCREMENTAL_TURN_V1"


class Playback:
    managed_exchange = True
    def __init__(self, fragments):
        self.by_site = {}
        self.stops = {tuple(f["source"]): i["grounds"][0] for f in fragments
                      for i in f.get("parse_issues", ()) if i["code"] == "COMPUTATION_LIMIT"}
        for f in fragments:
            for p in f["probes"]:
                self.by_site.setdefault(self.key(p), []).extend(p["responses"])

    def key(self, p):
        return digest(
            [p[k] for k in ("slot", "span", "question", "options", "grounds")]
        )

    def select_probe(self, text, probe):
        saved = self.by_site.get(self.key(asdict(probe)))
        return saved.pop(0) if saved else "?"


class Conversation:
    def __init__(self, session):
        self.session = session
        self.journal = session.store._journal
        from .learning import KIND as FEEDBACK

        self.feedback = [
            r["payload"]
            for r in self.journal.scan_unprocessed(payload_kinds={FEEDBACK})
        ]
        self.withdrawn = {
            tuple(r["payload"]["source"])
            for r in self.journal.scan_unprocessed(
                payload_kinds={"INCREMENTAL_ACT_WITHDRAWN"}
            )
        }
        self.entries = {}
        self.links = {}
        for rec in self.journal.scan_unprocessed(payload_kinds={KIND}):
            row = rec["payload"]
            self.index(row)

    def index(self, row):
        self.entries[row["turn"]["source"]] = row
        for f in row["fragments"]:
            if f["tag"]:
                self.links[tuple(f["tag"])] = f.get("event_links", [])

    def save(self, turn, text, steps, breaks, probes, *, partial=False, restored=None):
        fragments = []
        for step in steps:
            if not step.boundary:
                continue
            d = step.decision
            if restored and d.source in restored:
                fragments.append(restored[d.source])
                continue
            outcome = self.session.outcomes[d.source]
            report = outcome.report
            tag = (
                [report.observation_id, report.version]
                if report and report.applied
                else None
            )
            domains = []
            receipts = []
            if d.probes or outcome.probes:
                address = source_tag(report.observation_id, report.version) if report else source_tag(
                    resolve_observation(*d.source, binding=self.session.binding), turn.source_revision
                )
                for probe in (*d.probes, *outcome.probes):
                    item = probe_record(address, probe)
                    receipts.append(item)
                    if probe in d.probes and probe.effect in {"uncertain", "invalid"}:
                        values = item["candidates"]
                        domains.append(SupportedDomain(tuple(values), item["decision_id"], digest(values)).record())
            from .event_links import links_for
            fragments.append(
                dict(
                    source=list(d.source),
                    tag=tag,
                    act=outcome.act,
                    event_links=links_for(step, text, tag, self.session.store.ledger),
                    hypotheses=outcome.hypotheses,
                    implicit_probes=[asdict(p) for p in outcome.probes if p.slot == "causal_hypothesis"],
                    matches=[asdict(m) for m in outcome.matches],
                    dependencies=sorted(outcome.dependencies),
                    query=bool(d.query and outcome.act["function"] == "QUESTION"),
                    answered=[d.answer[0].turn.source, *d.answer[0].span]
                    if d.answer and tag
                    else None,
                    parse_issues=[asdict(i) for i in d.issues],
                    issues=[i.subcode or i.code for i in d.issues],
                    probes=[asdict(p) for p in d.probes],
                    domains=domains,
                    probe_decisions=receipts,
                    expectations=[str(e.closes_on) for e in d.expectations],
                    receipts=[r["result_hash"] for r in outcome.reads],
                    error=outcome.error,
                )
            )
        from .execution import active_run
        run = active_run.get()
        entry = dict(
            ordinal=run.ordinal if run else 0,
            costs=run.driver.costs.checkpoint(turn, fragments[0]["source"][1] if partial and fragments else None) if run else {},
            kind="INPUT_FRONTIER" if partial else KIND,
            turn=asdict(turn),
            text=None if partial else text,
            fragments=fragments,
            breaks=list(breaks),
            boundary_probes=[asdict(p) for p in probes],
        )
        self.journal.append("resolution_log", entry, run_id=turn.source)
        if not partial:
            self.index(entry)

    def restore(self, driver, source):
        from .driver import Driver

        row = self.entries[source]
        data = dict(row["turn"])
        if data.get("reply_span"):
            data["reply_span"] = tuple(data["reply_span"])
        if data.get("replacement"):
            data["replacement"] = tuple(data["replacement"])
        if data.get("previous_span"):
            data["previous_span"] = tuple(data["previous_span"])
        turn = Turn(**data)
        from .costs import Costs
        costs = Costs(driver.costs.limits, driver.costs.max_prompt_chars)
        costs.window_tokens = driver.costs.window_tokens
        costs.policy = driver.costs.policy
        replay = Driver(Playback(row["fragments"]), require_commit=True, costs=costs, release=driver.release)
        replay.breaks[source] = (row.get("breaks", ()), ())
        replay.questions = dict(driver.questions)
        replay.history = dict(driver.history)
        steps = replay.process(row["text"], turn)
        driver.costs.restore(row.get("costs", {}))
        driver.history[source] = turn, row["text"], steps
        self.restore_outcomes(row["fragments"])
        for step in steps:
            if step.decision.query and any(
                f["query"]
                and tuple(f["source"]) not in self.withdrawn
                and tuple(f["source"]) == step.decision.source
                for f in row["fragments"]
            ):
                driver.questions.setdefault(step.decision.source, step.decision.query)
        return steps

    def restore_outcomes(self, fragments):
        from .recall import Match
        from .runtime import Outcome

        for f in fragments:
            address = tuple(f["source"])
            live = self.session.store.ledger.paths() if f.get("matches") or f.get("hypotheses") else set()
            matches = tuple(
                Match(**m) for m in f.get("matches", ()) if m["support"] in live
                and all(edge["source"]["support"] in live for edge in m.get("relations", ())
                        if isinstance(edge.get("source"),dict) and "support" in edge["source"])
            )
            self.session.outcomes.setdefault(
                address,
                Outcome(act=f["act"], matches=matches, replayed=True, error=f["error"],
                        hypotheses=[edge for edge in f.get("hypotheses", ())
                                    if all(edge[k]["support"] in live for k in ("source","target"))]),
            )

    def restore_questions(self, driver):
        for source, row in self.entries.items():
            if any(f["query"] for f in row["fragments"]):
                self.restore(driver, source)
            for f in row["fragments"]:
                key = tuple(f["answered"] or ())
                if key in driver.questions and self.live(f):
                    q = driver.questions[key]
                    driver.questions[key] = replace(
                        q, state="ANSWERED", answers=(*q.answers, tuple(f["source"]))
                    )

    def live(self, f):
        tag = f["tag"]
        return (
            tag
            and self.session.store.ledger.data["observations"]
            .get(digest(tag), {})
            .get("status")
            == "LIVE"
        )

    def preview(self, source, speaker):
        row = self.entries[source[0]]
        if not speaker or speaker != row["turn"]["speaker"]:
            raise ValueError("Другой автор")
        fragment = next(
            f for f in row["fragments"] if tuple(f["source"]) == tuple(source)
        )
        if not fragment["tag"] and tuple(source) not in self.withdrawn:
            return dict(
                tag=None, removed=[], restored=[], version=fragment["act"]["version"]
            )
        if not self.live(fragment):
            raise ValueError("Версия неактивна")
        ledger = self.session.store.ledger
        before = ledger.f_visible()
        draft = type(ledger)(deepcopy(ledger.data))
        draft.retract(source_tag=fragment["tag"])
        after = draft.f_visible()
        return dict(
            tag=fragment["tag"],
            removed=sorted(before - after),
            restored=sorted(after - before),
            version=ledger.data.get("wal_seq"),
        )

    def withdraw(self, driver, source, speaker, preview):
        store = self.session.store
        with self.journal.atomic(), store._store._lock:
            store._refresh()
            if preview != self.preview(source, speaker):
                raise ValueError("Изменились основания")
            if preview["tag"] is None:
                self.journal.append(
                    "resolution_log",
                    dict(
                        kind="INCREMENTAL_ACT_WITHDRAWN",
                        source=list(source),
                        actor=speaker,
                        version=preview["version"],
                    ),
                    run_id=source[0],
                )
                self.withdrawn.add(tuple(source))
                driver.questions.pop(tuple(source), None)
                return
            store.retract_observation(
                *preview["tag"], trigger_ref=digest([source, speaker, preview]), writer=_REVISION
            )
            for k, q in driver.questions.items():
                if tuple(source) in q.answers:
                    left = tuple(a for a in q.answers if a != tuple(source))
                    driver.questions[k] = replace(
                        q, state="ANSWERED" if left else "OPEN", answers=left
                    )

    def connections(self, tag, scope, active):
        ledger = self.session.store.ledger
        supports = {}
        for sid in ledger.paths():
            s = ledger.data["supports"][sid]
            if (
                s.get("source_tag")
                and s["conclusion_ref"] in active
                and s.get("discourse_scope", "default") == scope
            ):
                supports.setdefault(tuple(s["source_tag"]), []).append(sid)
        if tuple(tag) not in supports:
            return ()
        result = []
        for row in self.entries.values():
            if row["turn"]["scope"] != scope:
                continue
            for fragment in row["fragments"]:
                edge = fragment["act"].get("edge")
                if not edge or edge.get("status") == "HYPOTHESIS" or tuple(fragment["tag"] or ()) not in supports:
                    continue
                target = self.entries.get(edge["target"])
                if not target:
                    continue
                alternatives = [
                    f
                    for f in target["fragments"]
                    if not edge.get("target_span")
                    or tuple(f["source"][1:]) == tuple(edge["target_span"])
                ]
                if len(alternatives) != 1:
                    continue
                other = alternatives[0]
                origin = tuple(fragment["tag"])
                dest = tuple(other["tag"] or ())
                if dest not in supports or tuple(tag) not in (origin, dest):
                    continue
                left, right = (
                    (dest, origin) if edge["relation"] == "RESULT" else (origin, dest)
                )
                result.append(
                    dict(
                        relation="CAUSE"
                        if edge["relation"] == "RESULT"
                        else edge["relation"],
                        source=left,
                        target=right,
                        author=edge["author"],
                        grounds=supports[left] + supports[right],
                    )
                )
        return tuple(result)

    def affected(self, confirmation):
        from .learning import signature

        if (
            not confirmation["confirmed"]
            or not set(confirmation["supports"]) <= self.session.store.ledger.paths()
        ):
            return ()
        matched = []
        for row in self.entries.values():
            turn = row["turn"]
            if (
                turn["speaker"] != confirmation["author"]
                or turn.get("replacement")
                or turn.get("function") != "AUTO"
            ):
                continue
            for fragment in row["fragments"]:
                source, start, end = address = tuple(fragment["source"])
                if (
                    fragment["tag"]
                    or fragment["query"]
                    or address in self.withdrawn
                    or not fragment["domains"]
                ):
                    continue
                for p in fragment["probes"]:
                    if p["effect"] != "uncertain":
                        continue
                    key = signature(
                        row["text"][start:end], p, turn["scope"], turn["speaker"]
                    )
                    if key and confirmation["rules"].get(key) in p["options"]:
                        matched.append(address)
                        break
        return tuple(matched)

    def reconsider(self, driver, confirmation):
        outputs = []
        for address in self.affected(confirmation):
            source, start, end = address
            identifier = "reconsider:" + digest([address, confirmation["tag"]])
            if identifier in self.entries:
                continue
            row = self.entries[source]
            prior = row["turn"]
            turn = Turn(
                identifier,
                prior["speaker"],
                prior["addressee"],
                prior["scope"],
                event_point=prior.get("event_point"),
                time_anchor=prior.get("time_anchor"),
                previous_source=source,
                previous_span=(start, end),
                relation="CONTINUATION",
            )
            text = row["text"][start:end]
            steps = driver.process(text, turn)
            outputs.append((text, steps))
        return outputs
