from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

from ah.model import CanonicalElement, Domain, FunctionSymbol, Group, Hypernode, Ref, RefKind

from .supports import SupportRecord


@dataclass(frozen=True, slots=True)
class KnowledgeView:
    element: CanonicalElement
    domain: Domain
    creation_sequence: int
    participants: dict[str, CanonicalElement]
    content_accessible: bool
    fact_visible: bool
    supports: tuple[dict, ...]
    eligible_support_ids: tuple[str, ...]
    assertions: tuple[dict, ...]
    eligible_assertion_ids: tuple[str, ...]
    bindings: tuple[dict, ...]
    usages: tuple[dict, ...]
    history: tuple[dict, ...]
    legacy_supports: tuple[SupportRecord, ...]


def _participants(store, element):
    if isinstance(element, Hypernode):
        operands = element.actants.values()
    elif isinstance(element, FunctionSymbol):
        operands = element.operands
    elif isinstance(element, Group):
        operands = element.members
    else:
        return {}
    return {
        ref.uid: store.get_element_any_domain(ref.uid)
        for ref in operands
        if isinstance(ref, Ref) and ref.kind not in (RefKind.S, RefKind.L)
    }


def _legacy_fact(core, uid):
    from ah.config import InferenceSettings
    from ah.inference.contracts import FormulaGoal, InferenceQuery
    from ah.inference.formula import GroundFormulaReasoner

    ref = core.ref(uid)
    query = InferenceQuery(FormulaGoal(ref))
    return GroundFormulaReasoner(core, InferenceSettings(), query)._premise_admissible(ref, frozenset())


def knowledge_view(core, uid, *, point, window, audit):
    from ah.formalizer.canonical_ledger import AdmissionLedger, matches_time
    from ah.formalizer.native_records import knowledge_index, record_index

    if point is not None and window is not None:
        raise ValueError("Specify either point or window")
    if window is not None and (len(window) != 2 or window[0] > window[1]):
        raise ValueError("Invalid time window")
    store = core.store
    domain = store.domain_of(uid)
    if domain is None:
        return None
    element = store.get_element_any_domain(uid)
    ledger = AdmissionLedger(dict(store._state.formalizer_state), core=core)
    data = ledger.data
    managed = uid in data["nodes"]
    paths = ledger.paths() if managed else set()
    accessible = not managed or uid in ledger.s_accessible(paths=paths)
    if not accessible and not audit:
        return None

    index = record_index(core, ledger)
    ids = sorted(index["supports"].get(uid, ()))
    supports = tuple(data["supports"][sid] for sid in ids)
    assertions = tuple(data["assertions"][aid] for aid in sorted(index["targets"].get(uid, ())))
    eligible = paths.intersection(ids)
    dates = tuple(
        a for a in assertions
        if a["support_record_id"] in eligible and a["status"] == "LIVE"
        and matches_time(a, point=point, window=window)
    )
    if point is not None or window is not None:
        eligible.intersection_update(a["support_record_id"] for a in dates)
    fact = bool(eligible)
    if not managed and isinstance(element, (Hypernode, FunctionSymbol)):
        fact = point is None and window is None and _legacy_fact(core, uid)
    targets, usages, history = knowledge_index(core, ledger)
    binding_ids = {bid for s in supports for bid in s.get("binding_refs", ())}
    binding_ids.update(targets.get(uid, ()))
    return deepcopy(KnowledgeView(
        element=element,
        domain=domain,
        creation_sequence=store.creation_sequence(uid),
        participants=_participants(store, element),
        content_accessible=accessible,
        fact_visible=fact,
        supports=supports,
        eligible_support_ids=tuple(sorted(eligible)),
        assertions=assertions,
        eligible_assertion_ids=tuple(a["assertion_id"] for a in dates),
        bindings=tuple(data["bindings"][bid] for bid in sorted(binding_ids)),
        usages=tuple(data["usage_links"][lid] for lid in usages.get(uid, ())),
        history=tuple(data["events"][pos] for pos in history.get(uid, ())),
        legacy_supports=core.supports.get(uid),
    ))
