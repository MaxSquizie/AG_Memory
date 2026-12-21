from dataclasses import dataclass
from .probes import ask
from ah.formalizer.canonical_ledger import digest


@dataclass(frozen=True)
class Contract:
    question: str
    sites: tuple[str, ...]
    status: str


CONTRACTS = {
    "sense": Contract(
        "Which registered sense fits this occurrence in context?",
        ("sense", "morphology"),
        "CANDIDATE",
    ),
    "phrase": Contract(
        "Which reading fits this complete expression, including a literal reading?",
        ("phrase",),
        "CANDIDATE",
    ),
    "compatibility": Contract(
        "Which interpretation is compatible with the predicate and its arguments?",
        ("role", "relation"),
        "HYPOTHESIS",
    ),
    "attachment": Contract(
        "Which admissible head governs the marked phrase?",
        ("attachment", "structure", "group"),
        "CANDIDATE",
    ),
    "role": Contract(
        "Which remaining semantic role fits the marked argument?",
        ("role",),
        "CANDIDATE",
    ),
    "valency": Contract(
        "Which argument frame fits the observed predicate use?",
        ("modality", "control"),
        "CANDIDATE",
    ),
    "implicit": Contract(
        "Which licensed participant fills the missing position?",
        ("subject", "control", "ellipsis"),
        "CANDIDATE",
    ),
    "reference": Contract(
        "Which live mention is referred to here?", ("reference",), "CANDIDATE"
    ),
    "equivalence": Contract(
        "Which candidate denotes the same entity or proposition in this scope?",
        ("designation", "reference"),
        "CANDIDATE",
    ),
    "causal_hypothesis": Contract(
        "Can the first event plausibly explain the second? Mere co-occurrence is insufficient. Use ? when uncertain.",
        ("causal_hypothesis",),
        "HYPOTHESIS",
    ),
    "temporal": Contract(
        "Which ordering of these events is supported beyond mere mention order?",
        ("temporal", "clause"),
        "HYPOTHESIS",
    ),
    "collective": Contract(
        "Is the predicate applied jointly or separately to the members?",
        ("group", "shared"),
        "CANDIDATE",
    ),
    "scale": Contract(
        "Which ordering on the given scale is warranted?", ("comparison",), "CANDIDATE"
    ),
    "factivity": Contract(
        "What commitment to the embedded content is licensed by the source?",
        ("source",),
        "HYPOTHESIS",
    ),
    "metaphor": Contract(
        "Which contextual reading explains the apparent nonliteral use?",
        ("speech_act", "phrase"),
        "HYPOTHESIS",
    ),
    "irony": Contract(
        "Does the context support an ironic reversal of the evaluation?",
        ("speech_act",),
        "HYPOTHESIS",
    ),
    "sarcasm": Contract(
        "Is there evidence of pointed mockery directed at a target?",
        ("speech_act",),
        "HYPOTHESIS",
    ),
    "request": Contract(
        "Which indirect action, if any, is the speaker requesting?",
        ("speech_act",),
        "HYPOTHESIS",
    ),
    "intention": Contract(
        "Which speaker commitment is supported by this utterance?",
        ("speech_act", "modality"),
        "HYPOTHESIS",
    ),
    "discourse": Contract(
        "Which discourse relation connects the addressed utterances?",
        ("discourse", "dialogue", "boundary"),
        "HYPOTHESIS",
    ),
    "scope": Contract(
        "Which admissible grouping preserves the intended scope?",
        ("scope", "shared", "detached", "predication"),
        "CANDIDATE",
    ),
    "explanation": Contract(
        "Which tentative explanation is consistent with the cited evidence?",
        ("causal_hypothesis", "discourse"),
        "HYPOTHESIS",
    ),
}


@dataclass(frozen=True)
class Selection:
    candidate: str | None
    status: str
    probe: object = None


def resolve(
    family,
    selector,
    source,
    span,
    text,
    alternatives,
    grounds,
    *,
    offset=0,
    forced=False,
    site=None,
):
    spec = CONTRACTS.get(family)
    if spec is None:
        if not isinstance(family, str) or not family.isascii() or not family.isidentifier() or site not in (None, family):
            raise ValueError("INVALID_SEMANTIC_SITE")
        spec = Contract("", (family,), "CANDIDATE")
    slot = site or spec.sites[0]
    if (
        slot not in spec.sites
        or not grounds
        or not source
        or not offset <= span[0] < span[1] <= offset + len(text)
    ):
        raise ValueError("INVALID_SEMANTIC_SITE")
    items = tuple(alternatives)
    ids = tuple(k for k, _ in items)
    labels = tuple(v for _, v in items)
    if len(set(ids)) != len(ids) or any(not v for v in ids + labels):
        raise ValueError("INVALID_SEMANTIC_ALTERNATIVES")
    if not ids or len({digest(v) for v in labels}) != len(labels):
        return Selection(None, "UNRESOLVED")
    if forced and len(ids) == 1 and family in {"attachment", "implicit", "scope"}:
        return Selection(ids[0], "STRUCTURAL")
    if selector is None:
        return Selection(None, "UNRESOLVED")
    probe, value = ask(
        selector,
        source,
        span,
        text,
        spec.question,
        labels,
        slot=slot,
        grounds=(family, *grounds),
        candidate_ids=ids,
        offset=offset,
    )
    if value is None:
        return Selection(None, "PROTOCOL_ERROR", probe)
    if value in {"0", "?"}:
        return Selection(None, "REJECTED" if value == "0" else "UNRESOLVED", probe)
    return Selection(ids[int(value) - 1], spec.status, probe)
