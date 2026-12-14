from dataclasses import asdict, dataclass

from ah.formalizer.canonical_ledger import digest
from ah.formalizer.pipeline import MorphProvider
from ah.formalizer.selection_protocol import ProtocolError, load_decision_schema
from ah.formalizer.state import ResourceProvenance
from ah.formalizer.tp_proposer import Hypothesis, StructureProposalReply, TEdge, TNode, validate_structure_reply
from ah.formalizer.v7_pipeline import interpret_full

from .driver import Step


ROLES = {"nsubj": "SUBJECT", "obj": "OBJECT", "iobj": "RECIPIENT"}


@dataclass(frozen=True, slots=True)
class FrontierGrammar:
    step: Step

    def evidence(self):
        decision = self.step.decision
        reading = decision.reading
        if not decision.admissible or reading is None or reading.pending or not reading.roots:
            raise ValueError("FRONTIER_NOT_ADMITTED")
        if any(a.label not in ROLES and a.label != "neg" for a in reading.arcs):
            raise ValueError("SCOPE_NOT_COVERED")
        return {
            "source": list(decision.source),
            "event_point": self.step.event_point,
            "scope": asdict(decision.scope) if decision.scope else None,
            "tokens": [[t.surface, t.start, t.end] for t in self.step.tokens],
            "forms": [[f.lemma, f.pos, sorted(f.grammemes), f.source, f.correction] for f in reading.morphology],
            "arcs": [[a.head, a.label, a.dependent, a.rule] for a in reading.arcs],
            "probes": [asdict(p) for p in decision.probes],
        }

    def __call__(self, state, release, request):
        evidence = self.evidence()
        if digest(evidence) != digest(state.observation["frontier_evidence"]):
            raise ProtocolError("FRONTIER_STALE")
        reading = self.step.decision.reading
        scope = self.step.decision.scope
        if len(state.evidence) != len(self.step.tokens):
            raise ProtocolError("TOKEN_ALIGNMENT")
        ids = []
        bindings = {}
        for ev, token, form in zip(state.evidence, self.step.tokens, reading.morphology, strict=True):
            offset = self.step.decision.source[1]
            if (ev.span, ev.start + offset, ev.end + offset) != (token.surface, token.start, token.end):
                raise ProtocolError("TOKEN_ALIGNMENT")
            matches = [v for v in ev.variants if v.lemma == form.lemma and v.pos == form.pos
                       and (not form.case or MorphProvider._CASE_MAP.get(form.case) in v.cases)
                       and (not form.number or v.number == form.number)
                       and (not form.gender or v.gender == form.gender)]
            if len(matches) != 1:
                raise ProtocolError("MORPHOLOGY_UNRESOLVED")
            ids.append(ev.token_id)
            value = asdict(matches[0])
            bindings[ev.token_id] = {**value, "cases": sorted(value["cases"]), "features": sorted(value["features"])}
        nodes = []
        edges = []
        entities = {}

        def node(kind, *indices):
            nodes.append(TNode(kind, tuple(ids[i] for i in indices)))
            return len(nodes)-1

        def operator(kind, anchors, children):
            parent = node(kind, *anchors)
            edges.extend(TEdge("OPERAND", parent, child, scope=True) for child in children)
            return parent

        def entity(index):
            if index not in entities:
                entities[index] = node("ENTITY", index)
            return entities[index]

        parts = []
        for root in reading.roots:
            predicate = node("PREDICATE", root)
            body = predicate
            for arc in reading.arcs:
                if arc.head != root:
                    continue
                if arc.label == "neg":
                    body = operator("NOT", (arc.dependent,), (body,))
                else:
                    edges.append(TEdge("ARGUMENT", predicate, entity(arc.dependent), ROLES[arc.label]))
            parts.append(body)
        if any(a.head not in reading.roots for a in reading.arcs):
            raise ProtocolError("UNSUPPORTED_NESTING")
        body = parts[0] if len(parts) == 1 else operator(scope.operator, scope.markers, parts)
        if scope and scope.binder is not None:
            variable = node("BOUND_VAR", scope.binder)
            edges.append(TEdge("BIND", variable, entity(scope.subject)))
            restriction = node("PREDICATE", scope.subject)
            edges.append(TEdge("ARGUMENT", restriction, entity(scope.subject), "SUBJECT"))
            implication = operator("IMPLIES", (scope.binder,), (restriction, body))
            quantified = operator("FORALL", (scope.binder,), (variable, implication))
            if scope.negation is not None:
                operator("NOT", (scope.negation,), (quantified,))
        hid = "incremental:" + digest(evidence)
        hyp = Hypothesis(hid, tuple(nodes), tuple(edges), alignment=tuple(ids))
        valid = validate_structure_reply(request, StructureProposalReply((hyp,)))
        provenance = ResourceProvenance(("ADR1_PREFIX",), {"release": release.sha256, "evidence": digest(evidence)})
        return valid, {hid: provenance}, {hid: bindings}


def commit_frontier(step, text, store, binding, release, selector, *, version=1, morph=None):
    grammar = FrontierGrammar(step)
    source, start, end = grammar.evidence()["source"]
    if any(text[t.start:t.end] != t.surface for t in step.tokens):
        raise ValueError("SOURCE_CHANGED")
    if release is None:
        raise ValueError("RESOURCE_MISSING")
    release.validate_store(store._store)
    return interpret_full(text[start:end], load_decision_schema(), selector, store, binding, release=release,
                          morph=morph, version=version, grammar=grammar,
                          raw_input={"source_id": source, "range": [start, end]})
