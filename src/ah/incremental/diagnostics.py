from dataclasses import dataclass


CODES = {
    "COMPUTATION_LIMIT": set(),
    "NO_FRAME": {"FRAME_MISSING", "SLOT_UNDECIDED"},
    "NO_GLOBAL_PARSE": {"NO_PARSE_VERIFIED", "RULE_GAP", "PENDING_CONTROL"},
    "UNRESOLVED": {"NO_DATA", "NO_ALTERNATIVE", "PROBE_NO_ANSWER", "END_OF_TEXT"},
    "ANIMACY_MISMATCH": set(), "NO_ANTECEDENT": set(), "NO_RELATION": set(),
    "SCOPE_NOT_COVERED": set(), "AMBIGUOUS": set(), "CONFLICT": set(),
}


@dataclass(frozen=True, slots=True)
class ParseIssue:
    phase: str
    code: str
    subcode: str | None
    source_ref: tuple[str, int, int]
    grounds: tuple
    blocks_frontier: bool
    disposition: str | None = None


Issue = ParseIssue

CODES.update({code: set() for code in (
    "SPEECH_ACT_UNRESOLVED", "CONNECTIVE_NOT_COVERED", "STRUCTURE_NOT_COVERED",
    "PROPOSAL_INVALID", "PROPOSAL_BUDGET", "PROVIDER_UNAVAILABLE", "PROTOCOL_ERROR",
    "OPEN_SEMANTIC_INFERENCE_FORBIDDEN", "COVERAGE_INCOMPLETE", "BUDGET_EXHAUSTED",
    "COMPUTATION_LIMIT", "SEARCH_INCOMPLETE",
)})


def issue(reason, source, *grounds, terminal=False, defer=False):
    code = next((name for name, subs in CODES.items() if reason in subs), reason)
    if code not in CODES or (reason == code and CODES[code]):
        raise ValueError(reason)
    if terminal and reason == "PENDING_CONTROL":
        return issue("END_OF_TEXT", source, reason, *grounds, terminal=True, defer=defer)
    return ParseIssue("TERMINAL" if terminal else "PENDING", code, None if reason == code else reason,
                 source, grounds, reason not in {"ANIMACY_MISMATCH", "NO_ANTECEDENT"},
                 "DEFER" if defer else None)
