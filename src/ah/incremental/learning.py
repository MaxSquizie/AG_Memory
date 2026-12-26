from dataclasses import asdict

from ah.formalizer.canonical_ledger import digest
from ah.integration.contracts import (
    ActivationSeedRequest,
    RefutationRequest,
    SeedReason,
)

from .morphology import original_readings
from .segmentation import source_tokens

KIND = "INCREMENTAL_FEEDBACK_V1"


def signature(text, probe, scope, speaker):
    if probe["slot"] not in {
        "role",
        "morphology",
        "attachment",
        "control",
        "modality",
    }:
        return
    start = probe["context"][0]
    tokens = source_tokens(text)
    shape = []
    for token in tokens:
        forms = original_readings(token)
        shape.append(sorted((f.lemma, sorted(f.grammemes)) for f in forms if not f.correction))
    span = [
        i
        for i, t in enumerate(tokens)
        if probe["span"][0] <= start + t.start and start + t.end <= probe["span"][1]
    ]
    if any(len({lemma for lemma, _ in readings}) > 1 for readings in shape) and probe["slot"] == "morphology":
        return
    return digest(
        [
            "structural-v2",
            scope,
            speaker,
            shape,
            span,
            probe["slot"],
            probe["question"],
            sorted(probe["options"]),
            probe["grounds"],
        ]
    )


def feedback(log, address, speaker, confirm):
    session = log.session
    store = session.store
    with log.journal.atomic(), store._store._lock:
        store._refresh()
        tag = log.preview(address, speaker)["tag"]
        if not tag:
            raise ValueError("Нет записи")
        ledger = store.ledger
        record = log.entries[address[0]]
        fragment = next(
            f for f in record["fragments"] if tuple(f["source"]) == tuple(address)
        )
        if fragment.get("dependencies"):
            raise ValueError("Нужно независимое подтверждение")
        supports = {
            sid: ledger.data["supports"][sid]["conclusion_ref"]
            for sid in ledger.paths()
            if ledger.data["supports"][sid].get("source_tag") == tag
        }
        if not supports:
            raise ValueError("Нет действующей опоры")
        if any(
            r["payload"]["tag"] == tag
            for r in log.journal.scan_unprocessed(payload_kinds={KIND})
        ):
            return False
        rules = {}
        for probe in fragment["probes"]:
            key = signature(
                record["text"][address[1] : address[2]],
                probe,
                record["turn"]["scope"],
                speaker,
            )
            if (
                key
                and probe["responses"][-1].isdigit()
                and int(probe["responses"][-1]) > 0
            ):
                rules[key] = probe["options"][int(probe["responses"][-1]) - 1]
        event = dict(
            kind=KIND,
            tag=tag,
            author=speaker,
            supports=supports,
            rules=rules if confirm else {},
            confirmed=confirm,
        )
        log.journal.append("resolution_log", event, run_id=address[0])
        log.feedback.append(event)
        refs = tuple(
            store._core.ref(uid)
            for uid in sorted(set(supports.values()))
            if store._store.kind_of(uid).value == "N"
        )
        if confirm:
            session.ignition.apply_seed_requests(
                tuple(
                    ActivationSeedRequest(r, SeedReason.REACTIVATED_FACT) for r in refs
                )
            )
        else:
            session.ignition.apply_refutation_requests(
                tuple(RefutationRequest(r) for r in refs)
            )
        if refs:
            session.ignition.tick(include_pacemaker=False)
        return True


class Assisted:
    managed_exchange = True
    def __init__(self, base, session, turn, outcome):
        self.base = base
        self.turn = turn
        self.outcome = outcome
        self.events = []
        live = session.store.ledger.paths()
        for event in session.conversation.feedback:
            if event["author"] != turn.speaker or not event["rules"]:
                continue
            if set(event["supports"]) <= live and set(
                event["supports"].values()
            ).intersection(outcome.active):
                self.events.append(event)

    def select_probe(self, text, probe):
        key = signature(text, asdict(probe), self.turn.scope, self.turn.speaker)
        applicable = [event for event in self.events if key and key in event["rules"]]
        values = {event["rules"][key] for event in applicable}
        if len(values) == 1 and (value := values.pop()) in probe.options:
            self.outcome.dependencies.update(sid for event in applicable for sid in event["supports"])
            return str(probe.options.index(value) + 1)
        if not getattr(type(self.base), "managed_exchange", False):
            from .exchange import position
            def invoke():
                if hasattr(type(self.base), "select_probe"):
                    return self.base.select_probe(text, probe)
                return self.base.select_options(text, probe.question, probe.options)
            exchange = position.get()
            if exchange:
                return exchange.send([text, probe.question, probe.options], type(self.base).__qualname__, {}, invoke)
            return invoke()
        if hasattr(type(self.base), "select_probe"):
            return self.base.select_probe(text, probe)
        return type(self.base).select_options(
            self.base, text, probe.question, probe.options
        )
