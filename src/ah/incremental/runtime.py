from dataclasses import asdict, dataclass, field
from uuid import uuid4
from .execution import active_run
from .costs import Exhausted

from ah.formalizer.canonical_ledger import digest
from ah.formalizer.pipeline import t0, t1
from ah.integration.contracts import ActivationSeedRequest, SeedReason

from .ir_compiler import commit_answer, commit_ellipsis, commit_frontier
from .reference import ActiveReferences, WorkingSet, reference_sites


@dataclass
class Outcome:
    state: object = None
    report: object = None
    probes: list = field(default_factory=list)
    reads: list = field(default_factory=list)
    error: str = ""
    replayed: bool = False
    matches: tuple = ()
    candidates: list = field(default_factory=list)
    hypotheses: list = field(default_factory=list)
    context: list = field(default_factory=list)
    previous: dict | None = None
    model: str = ""
    proof: dict | None = None
    active: tuple = ()
    act: dict = field(default_factory=dict)
    dependencies: set = field(default_factory=set)
    trace: list = field(default_factory=list)


class MemorySession:
    def __init__(self, store, binding, release, ignition):
        if store._core is not ignition.core:
            raise ValueError("MISMATCHED_MEMORY")
        self.store, self.binding, self.release, self.ignition = (
            store,
            binding,
            release.pin(),
            ignition,
        )
        store._journal.reuse_verified_prefix = True
        from .conversation import Conversation

        self.conversation = Conversation(self)
        self.open_references = ActiveReferences(store, binding, self.release, ignition)
        self.outcomes = {}
        self.current = None

    def begin(self, text, turn, prefix, end):
        start = prefix.tokens[0].start
        source = turn.source, start, prefix.tokens[-1].end
        if source in self.outcomes:
            raise ValueError("Source revision conflict")
        ws = WorkingSet(
            self.store,
            self.release,
            self.ignition,
            digest([active_run.get().run_id, source]) if active_run.get() else uuid4().hex,
            (),
            snapshots=self.binding,
            base=active_run.get().fragment_context(source) if active_run.get() else None,
        )
        self.current = ws
        state = t0(text[start:end])
        t1(state, preserve_variants=True, shared_form_expansion=False)
        state.observation = {
            "structural_contract": "incremental",
            "coreference_sources": (),
        }
        addresses = []
        if (
            self.release.resources.get("CorefPolicy")
            and self.store.ledger.data["supports"]
        ):
            for token, domain in zip(prefix.tokens, prefix.domains, strict=True):
                if any(
                    f.pos in {"NOUN", "NPRO"}
                    and not f.correction
                    and f.person not in {"1per", "2per", "1st", "2nd"}
                    for f in domain
                ):
                    addresses.append(f"tok:{token.start - start}:{token.end - start}")
        request = dict(
            kind="REFERENCE" if addresses else "READ_REMAINDER",
            decision_ref="input",
            region_ref=turn.scope,
            source_range=(0, len(state.text)),
            cue_token_refs=addresses,
            proof_goals=[],
            source_tags=(),
            source_digest=digest(
                [source, state.text, turn.scope, turn.speaker, turn.addressee]
            ),
            sensory_seed=self.ignition.settings.seeds.sensory_symbol,
            query_seed=self.ignition.settings.seeds.query_recall
            if "?" in text[source[2] : end]
            else 0.0,
        )
        ws.reader.trace = []
        result = ws.reader.read(state, request)
        self.outcomes[source] = Outcome(
            reads=list(state.context_reads),
            active=tuple(r.uid for r in ws.reader.engine.workspace_refs()),
            trace=ws.reader.trace,
        )
        for address in addresses:
            key = digest([source, turn.scope, text, address, ws.reader.run_id])
            ws.cache[key] = result, tuple(state.context_reads)

    def antecedents(self, driver, turn, history):
        active = {r.uid for r in self.current.reader.engine.workspace_refs()}
        ledger = self.store.ledger
        allowed = {
            tuple(s["source_tag"])
            for key in ledger.paths()
            if (s := ledger.data["supports"][key]).get("source_tag")
            and s["conclusion_ref"] in active
            and s.get("discourse_scope", "default") == turn.scope
        }
        sources = {
            tuple(f["source"])
            for row in self.conversation.entries.values()
            for f in row["fragments"]
            if f["tag"] and tuple(f["tag"]) in allowed
        }
        for source, _, _ in sorted(sources):
            if source not in driver.history:
                history.extend(self.conversation.restore(driver, source))
        return [s for s in history if s.boundary and s.decision.source in sources]

    def finish(self, driver, step, text):
        d = step.decision
        result = self.outcomes[d.source]
        ws = self.current
        self.current = None
        from .pragmatics import interpret

        turn = driver.history[d.source[0]][0]
        result.act = interpret(turn, step, text, driver.selector, self.conversation)
        automatic = getattr(type(driver.selector), "automatic", False)
        if turn.function == "AUTO" and step.boundary != "?":
            from .degrees import correlation
            pair = correlation(step)
            if pair:
                result.act.update(function="CORRELATION", parts=pair)
                return
        discourse = (result.previous and not turn.previous_source and not turn.replacement
                     and result.act["function"] == "ASSERTION"
                     and (d.reading and (d.reading.morphology[0].pos == "CONJ" or any(a.label == "advmod" and a.dependent == 0 for a in d.reading.arcs))
                          or (result.previous["source"][0] == turn.source and d.reading
                              and any(r.kind in {"conditional_mood", "TEMPORAL"} for r in d.regions))))
        if automatic and turn.function == "AUTO" and discourse:
            from .contextual import decide
            decide(driver.selector, step, text, result)
        if result.act["function"] not in {"ASSERTION", "QUESTION"}:
            return
        if result.act["function"] == "QUESTION" and ws.reader.validate_context_receipts(result.reads)["status"] == "CURRENT":
            from .deduction import derive
            result.proof = derive(self, turn, step, result)
        if result.act["function"] == "QUESTION" and not d.query:
            from .degrees import comparison_answer
            if ws.reader.validate_context_receipts(result.reads)["status"] == "CURRENT":
                result.matches = comparison_answer(self, turn, step, set(result.active))
            return
        if d.query:
            from .recall import lookup

            references = {}
            if d.reading:
                from .ir_compiler import ROLES

                for a in d.reading.arcs:
                    form = a.dependent_reading
                    if (
                        a.label not in ROLES
                        or form.pos != "NPRO"
                        or "3per" not in form.grammemes
                        or form.lemma in {"кто", "что"}
                    ):
                        continue
                    if not self.release.resources.get("CorefPolicy"):
                        return
                    selected, receipts, probe = ws.resolve(
                        step, text, a.dependent, driver.selector
                    )
                    if probe:
                        result.probes.append(probe)
                    result.reads.extend(r for r in receipts if r not in result.reads)
                    if len(selected) != 1:
                        return
                    references[ROLES[a.label]] = selected[0][1]
            with self.store._journal.atomic(), self.store._store._lock:
                if (
                    ws.reader.validate_context_receipts(result.reads)["status"]
                    == "CURRENT"
                ):
                    tense = (
                        d.reading.morphology[d.reading.roots[0]].tense
                        if d.reading and len(d.reading.roots) == 1
                        else None
                    )
                    if not d.query.alternatives:
                        result.matches = lookup(
                            self, d.query, set(result.active), tense, references, result.candidates,
                            reading=d.reading,
                        )
            if result.candidates and not result.matches and not result.proof:
                from .event_links import propose
                propose(result, driver.selector, d.query)
                with self.store._journal.atomic(), self.store._store._lock:
                    live = self.store.ledger.paths()
                    result.hypotheses = [
                        edge for edge in result.hypotheses
                        if all(edge[k]["support"] in live for k in ("source", "target"))
                        and ws.reader.validate_context_receipts(result.reads)["status"] == "CURRENT"
                    ]
            return
        if not d.admissible or result.act["function"] != "ASSERTION":
            return
        args = self.store, self.binding, self.release, driver.selector
        try:
            target = None
            if turn.source_revision > 1 and not turn.replacement:
                parent = self.binding.predecessor(turn.source, turn.source_revision, d.source[1:])
                if parent:
                    for v in reversed(self.binding.versions(parent)):
                        tag = [parent, v]
                        row = self.store.ledger.data["observations"].get(digest(tag), {})
                        if row.get("status") == "LIVE":
                            target = tag
                            ws.excluded_tag = tuple(tag)
                            break
            if turn.replacement:
                if d.answer or d.recovery:
                    raise ValueError("Нужна самостоятельная замена")
                target = self.conversation.preview(turn.replacement, turn.speaker)[
                    "tag"
                ]
                if (
                    self.conversation.entries[turn.replacement[0]]["turn"]["scope"]
                    != turn.scope
                ):
                    raise ValueError("Другая область")
                if not target:
                    raise ValueError("Нет исходного утверждения")
                ws.excluded_tag = tuple(target)
            refs = []
            if (
                not d.answer
                and not d.recovery
                and self.release.resources.get("CorefPolicy")
            ):
                for i in (
                    reference_sites(d.reading)
                    if self.store.ledger.data["supports"]
                    else ()
                ):
                    selected, receipts, probe = ws.resolve(
                        step, text, i, driver.selector
                    )
                    refs.extend(selected)
                    result.reads.extend(r for r in receipts if r not in result.reads)
                    if probe:
                        result.probes.append(probe)
            if ws.reader.validate_context_receipts(result.reads)["status"] != "CURRENT":
                raise ValueError("STALE_CONTEXT")
            if d.answer:
                pair = commit_answer(driver, step, *args)
            elif d.recovery:
                pair = commit_ellipsis(driver, step, *args)
            else:
                pair = commit_frontier(
                    step,
                    text,
                    *args,
                    references=refs,
                    replacement=target,
                    source_revision=turn.source_revision,
                    dependencies=sorted(result.dependencies),
                    reads=result.reads,
                    reference_probes=[asdict(p) for p in result.probes],
                )
            result.state, result.report = pair
            if result.report.applied:
                requests = tuple(
                    ActivationSeedRequest(
                        self.store._core.ref(uid),
                        SeedReason.CORRECTION if target else SeedReason.NEW_FACT,
                    )
                    for uid in dict.fromkeys(result.report.node_refs)
                )
                if requests:
                    self.ignition.apply_seed_requests(requests)
                    self.ignition.tick(include_pacemaker=False)
        except Exhausted:
            raise
        except (ValueError, RuntimeError, OSError, LookupError, TypeError) as exc:
            result.error = str(exc) or type(exc).__name__
