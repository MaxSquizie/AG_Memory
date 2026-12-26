from .probe_templates import Axis, Focus
from dataclasses import dataclass

from ah.formalizer.attention_context import (
    AttentionContextReader,
    freeze_attention_base,
)
from ah.formalizer.canonical_ledger import digest
from ah.formalizer.pipeline import t0, t1

from .groups import unit_members
from .probes import ask


@dataclass(frozen=True, slots=True)
class ReferenceChoice:
    index: int
    target: str
    supports: tuple[str, ...]
    label: str
    soft_mismatch: bool
    kind: str = "ENTITY"
    address: str = ""


def compatible(form, features):
    return all(
        not getattr(form, name)
        or not features.get(name)
        or getattr(form, name) == features[name]
        for name in ("gender", "number")
    )


def reference_sites(reading):
    for i, form in enumerate(reading.morphology):
        if form.pos not in {"NPRO", "NOUN"} or form.person in {
            "1st",
            "2nd",
            "1per",
            "2per",
        }:
            continue
        if form.correction or unit_members(reading, i) != (i,):
            continue
        if any(
            a.dependent == i and a.label in {"nsubj", "nsubj:pass", "obj", "iobj"}
            for a in reading.arcs
        ):
            yield i


def nominal_match(store, row, name, form, evidence):
    binding = store.ledger.data["bindings"].get(
        row.get("memory_binding_ref", row.get("binding_ref"))
    )
    if not binding:
        return False
    mention = binding.get("mention_ref")
    if not mention:
        return False
    entity = store._store.get_element_any_domain(row["entity_ref"])
    label = entity.properties.get("name")
    if label and str(label.value).casefold() == name.casefold():
        return True
    if not evidence:
        return False
    offset = evidence["source"][1]
    tokens = evidence["tokens"]
    for token, saved in zip(tokens, evidence["forms"], strict=True):
        raw, start, end = token
        if mention == f"tok:{start - offset}:{end - offset}":
            return raw.casefold() == name.casefold() or (
                saved[1] == "NOUN" and saved[0] == form.lemma
            )
    span = evidence.get("mention_ranges", {}).get(binding.get("mention_ref"))
    if not span:
        return False
    for region in evidence.get("regions", ()):
        if region["kind"] != "abbreviation" or tuple(
            n.casefold() for n in region["evidence"]
        ) != (name.casefold(),):
            continue
        members = region["members"][:-1]
        if list(span) == [
            tokens[members[0]][1] - offset,
            tokens[members[-1]][2] - offset,
        ]:
            return True
    return False


class ActiveReferences:
    """Filter existing workspace bindings without seeding or advancing the engine."""

    def __init__(self, store, snapshots, release, ignition, sources=()):
        self.release = release
        self.ignition = ignition
        self.store = store
        self.snapshots = snapshots
        self.sources = sources

    def matches_open(self, source, scope, text, token, forms):
        from ah.formalizer.coreference import freeze_context

        if not self.release.resources.get("CorefPolicy"):
            return False
        active = {r.uid for r in self.ignition.workspace_refs()}
        if not active:
            return False
        rows = freeze_context(self.store, self.release, (), active_refs=active, incremental=True)
        return any(self._choices({"rows": rows}, scope, token.surface, form, -1, allow_open=True)
                   for form in forms)

    def _choices(self, result, scope, name, form, index, *, allow_open=False):
        choices = []
        evidence_by_source = {}
        for row in result["rows"]:
            if tuple(row["source_tag"])==getattr(self,"excluded_tag",None):continue
            kind = row.get("reference_kind", "ENTITY")
            if kind == "EVENT" and not (
                form.pos == "NPRO"
                and form.gender in {"neut", None}
                and form.number != "plur"
            ):
                continue
            if kind == "GROUP" and form.number != "plur":
                continue
            if row.get("referential_placeholder") and not allow_open:
                continue
            if self.sources and tuple(row["source_tag"]) not in self.sources:
                continue
            supports = tuple(row["premise_support_refs"])
            ledger = self.store.ledger
            if not supports or any(
                ledger.data["supports"][s].get("discourse_scope", "default")
                != scope
                for s in supports
            ):
                continue
            if form.pos == "NOUN" and not row.get("referential_placeholder"):
                if self.snapshots is None:
                    from ah.formalizer.run_binding import InterpretationRunBinding

                    self.snapshots = InterpretationRunBinding(
                        self.store._journal
                    )
                tag = tuple(row["source_tag"])
                if tag not in evidence_by_source:
                    snapshot = self.snapshots.input_snapshot(*tag) or {}
                    evidence_by_source[tag] = snapshot.get("frontier_evidence", {})
                if not nominal_match(
                    self.store, row, name, form, evidence_by_source[tag]
                ):
                    continue
            variants = [f for f in row["features"] or [{}] if compatible(form, f)]
            if not variants:
                continue
            soft = bool(
                form.animacy
                and all(
                    f.get("animacy") and f["animacy"] != form.animacy for f in variants
                )
            )
            roles = sorted(
                {
                    role
                    for sid in supports
                    for role, target in ledger.data["nodes"][
                        ledger.data["supports"][sid]["conclusion_ref"]
                    ]
                    .get("actants", {})
                    .items()
                    if target == row["entity_ref"]
                }
            )
            address = f"{kind} {','.join(roles)} {row.get('memory_anchor_range', ())} v{row['source_tag'][1]}"
            choices.append(
                ReferenceChoice(
                    index,
                    row["entity_ref"],
                    supports,
                    row["label"],
                    soft,
                    kind,
                    address,
                )
            )
        return tuple(choices)


class WorkingSet(ActiveReferences):
    def __init__(self, store, release, ignition, run_id, sources, *, snapshots=None, base=None):
        super().__init__(store, snapshots, release, ignition)
        self.cache = {}
        self.sources = tuple(dict.fromkeys(tuple(tag) for tag in sources))
        if any(
            len(tag) != 2
            or not isinstance(tag[0], str)
            or not tag[0]
            or type(tag[1]) is not int
            or tag[1] < 1
            for tag in self.sources
        ):
            raise ValueError("COREF_SOURCE_INVALID")
        self.base = base if base is not None else freeze_attention_base(store, ignition)
        self.reader = AttentionContextReader(
            store, release, ignition, run_id, self.base
        )

    def recall(self, source, scope, text, token):
        start, end = source[1:]
        address = f"tok:{token.start - start}:{token.end - start}"
        key = digest([source, scope, text, address, self.reader.run_id])
        if key in self.cache:
            return self.cache[key]
        state = t0(text[start:end])
        t1(state, preserve_variants=True, shared_form_expansion=False)
        if not any(t.token_id == address for t in state.evidence):
            return {"rows": []}, ()
        state.observation = {
            "structural_contract": "incremental",
            "coreference_sources": self.sources,
        }
        request = {
            "kind": "REFERENCE",
            "decision_ref": address + "|reference",
            "region_ref": scope,
            "source_range": (0, len(state.text)),
            "cue_token_refs": [address],
            "proof_goals": [],
            "source_tags": self.sources,
            "source_digest": digest([text, source, scope]),
        }
        result = self.reader.read(state, request)
        self.cache[key] = result, tuple(state.context_reads)
        return self.cache[key]

    def candidates(self, step, text, index):
        form = step.decision.reading.morphology[index]
        result, receipts = self.recall(
            step.decision.source, step.discourse_scope, text, step.tokens[index]
        )
        return self._choices(result, step.discourse_scope, step.tokens[index].surface, form, index), receipts

    def matches_open(self, source, scope, text, token, forms):
        # Only consult rows already activated for this fragment. Never ignite
        # more memory or resolve a reference while testing a syntax branch.
        address = f"tok:{token.start - source[1]}:{token.end - source[1]}"
        key = digest([source, scope, text, address, self.reader.run_id])
        if key not in self.cache:
            return False
        result, _ = self.cache[key]
        return any(self._choices(result, scope, token.surface, form, -1, allow_open=True)
                   for form in forms)

    def resolve(self, step, text, index, selector):
        choices, receipts = self.candidates(step, text, index)
        if not choices or selector is None:
            return (), receipts, None
        token = step.tokens[index]
        labels = tuple(
            c.label + (" (animacy mismatch)" if c.soft_mismatch else "")
            for c in choices
        )
        if len(set(labels)) != len(labels):
            labels = tuple(
                f"{label} [{c.address}]" for label, c in zip(labels, choices)
            )
            if len(set(labels)) != len(labels):
                return (), receipts, None
        probe, answer = ask(
            selector,
            step.decision.source[0],
            (token.start, token.end),
            text[step.decision.source[1] : step.decision.source[2]],
            Focus(Axis.REFERENCE,target=f"{token.surface} [{token.start},{token.end})"),
            labels,
            slot="reference",
            offset=step.decision.source[1],
            grounds=(
                "live_support",
                "attention",
                "agreement",
                *(digest([c.target, c.supports]) for c in choices),
            ),
        )
        if answer in (None, "0", "?"):
            return (), receipts, probe
        if self.reader.validate_context_receipts(receipts)["status"] != "CURRENT":
            raise ValueError("STALE_CONTEXT")
        choice = choices[int(answer) - 1]
        return ((index, choice.target, choice.supports),), receipts, probe


def merged_into(store, placeholder):
    entity = store._store.get_element_any_domain(placeholder)
    origin = entity.meta.get("referential_placeholder")
    if not origin:
        return None
    ledger = store.ledger
    live = ledger.paths()
    targets = {
        b["target_ref"]
        for bid, b in ledger.data["bindings"].items()
        if b.get("source_tag", [None])[0] == origin["source_tag"][0]
        and b.get("mention_ref") == origin["mention_ref"]
        and ledger.binding_live(bid, live)
        and any(bid in ledger.data["supports"][s].get("binding_refs", ()) for s in live)
    }
    if len(targets) != 1 or placeholder in targets:
        return None
    return next(iter(targets))
