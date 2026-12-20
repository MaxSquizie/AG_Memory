from dataclasses import asdict

from .candidate_ir import compute_coverage
from .canonical_ledger import digest


def slot_status(choice, diagnostics):
    outcome = choice.outcome
    if outcome == "RESOLVED":
        return "RESOLVED_LOCAL", None
    targets = {choice.frame_id, choice.frame_id.removesuffix("|" + choice.slot_id)}
    codes = [d.code for d in diagnostics if d.detail in targets]
    for code in (outcome, *codes):
        if code in {"COMPUTATION_LIMIT", "BUDGET_EXHAUSTED", "PROPOSAL_BUDGET"}:
            return "FROZEN", code
    if outcome not in (None, "UNRESOLVED"):
        return "PROVISIONAL", outcome
    if choice.unresolved_reason:
        return "PROVISIONAL", choice.unresolved_reason
    if codes:
        return "PROVISIONAL", codes[0]
    if choice.selector_outcome in {
        "INSUFFICIENT_CONTEXT",
        "NONE_FIT",
        "MULTIPLE_ADMISSIBLE",
    }:
        return "PROVISIONAL", choice.selector_outcome
    if choice.search_complete is False:
        return "PROVISIONAL", "SEARCH_INCOMPLETE"
    return "PROVISIONAL", "AMBIGUOUS" if len(choice.candidates) > 1 else "NO_DATA"


def coverage(state):
    covered, missing = [], []
    opened = False
    surface = 0
    for frame in state.frames:
        key = frame.frame_id
        choice = state.decisions.get(key + "|predicate_value")
        if (
            frame.semantic.get("structural_unresolved")
            or frame.semantic.get("partial_composition")
            or not choice
            or choice.outcome != "RESOLVED"
            or not choice.selected
        ):
            missing.append(key)
            continue
        covered.append(key)
        for label in choice.selected:
            spec = frame.semantic.get("candidate_specs", {}).get(label, {})
            opened |= spec.get("sense_kind") == "OPEN_LEXICAL"
            surface += sum(v == "SURFACE_ARG" for v in spec.get("roles", {}).values())
    if state.observation.get("partial_compositions") and not missing:
        missing.append("partial_composition")
    return asdict(
        compute_coverage(
            covered,
            missing,
            open_lexical=opened,
            surface_role_count=surface,
            useful_candidate=bool(covered),
        )
    )


def fragment_map(state):
    from .composition_tree import forests, leaves

    result = {f.frame_id: [f.frame_id] for f in state.frames}
    for tree in forests(state.frames, state.logical_roots):
        for key in leaves(tree):
            result.setdefault(key, []).append("logical:" + digest(tree)[:16])
    for frame in state.frames:
        for ref in (frame.predicate_token_ref, *frame.argument_token_refs):
            if ref:
                result.setdefault(ref, []).extend(result[frame.frame_id])
    return result


def publication(index, batch, ledger):
    if not batch:
        return
    receipt = ledger["decisions"].get(batch)
    tag = index["source"]["source_tag"]
    retired = ledger["observations"].get(digest(tag), {}).get("status") == "SUPERSEDED"
    if retired:
        index["version_state"] = "SUPERSEDED"
    elif receipt:
        index["version_state"] = "COMMITTED"
    admitted = set(receipt["committed"]) if receipt else set()
    for slot in index["decisions"].values():
        if retired:
            slot["machine_state"] = "SUPERSEDED"
        elif slot["machine_state"] == "JOURNALED" and receipt:
            slot["machine_state"] = (
                "COMMITTED"
                if admitted.intersection(slot["fragment_refs"])
                else "RESOLVED_LOCAL"
            )
