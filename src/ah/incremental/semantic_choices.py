from .probe_templates import Axis
from dataclasses import dataclass
from .probes import ask
from .probe_support import reduce_domain
from ah.formalizer.canonical_ledger import digest


@dataclass(frozen=True)
class Contract:
    axis: Axis
    sites: tuple[str, ...]
    status: str


CONTRACTS = {
    "sense": Contract(
        Axis.SENSE,
        ("sense", "morphology"),
        "CANDIDATE",
    ),
    "phrase": Contract(
        Axis.PHRASE,
        ("phrase",),
        "CANDIDATE",
    ),
    "compatibility": Contract(
        Axis.COMPATIBILITY,
        ("role", "relation"),
        "HYPOTHESIS",
    ),
    "attachment": Contract(
        Axis.ATTACHMENT,
        ("attachment", "structure", "group"),
        "CANDIDATE",
    ),
    "role": Contract(
        Axis.ROLE,
        ("role",),
        "CANDIDATE",
    ),
    "valency": Contract(
        Axis.VALENCY,
        ("modality", "control"),
        "CANDIDATE",
    ),
    "implicit": Contract(
        Axis.IMPLICIT,
        ("subject", "control", "ellipsis"),
        "CANDIDATE",
    ),
    "reference": Contract(Axis.REFERENCE, ("reference",), "CANDIDATE"),
    "equivalence": Contract(
        Axis.EQUIVALENCE,
        ("designation", "reference"),
        "CANDIDATE",
    ),
    "causal_hypothesis": Contract(
        Axis.CAUSAL_HYPOTHESIS,
        ("causal_hypothesis",),
        "HYPOTHESIS",
    ),
    "temporal": Contract(
        Axis.TEMPORAL,
        ("temporal", "clause"),
        "HYPOTHESIS",
    ),
    "collective": Contract(
        Axis.COLLECTIVE,
        ("group", "shared"),
        "CANDIDATE",
    ),
    "scale": Contract(Axis.SCALE, ("comparison",), "CANDIDATE"),
    "factivity": Contract(
        Axis.FACTIVITY,
        ("source",),
        "HYPOTHESIS",
    ),
    "metaphor": Contract(
        Axis.METAPHOR,
        ("speech_act", "phrase"),
        "HYPOTHESIS",
    ),
    "irony": Contract(
        Axis.IRONY,
        ("speech_act",),
        "HYPOTHESIS",
    ),
    "sarcasm": Contract(
        Axis.SARCASM,
        ("speech_act",),
        "HYPOTHESIS",
    ),
    "request": Contract(
        Axis.REQUEST,
        ("speech_act",),
        "HYPOTHESIS",
    ),
    "intention": Contract(
        Axis.INTENTION,
        ("speech_act", "modality"),
        "HYPOTHESIS",
    ),
    "discourse": Contract(
        Axis.DISCOURSE,
        ("discourse", "dialogue", "boundary"),
        "HYPOTHESIS",
    ),
    "scope": Contract(
        Axis.SCOPE,
        ("scope", "shared", "detached", "predication"),
        "CANDIDATE",
    ),
    "explanation": Contract(
        Axis.EXPLANATION,
        ("causal_hypothesis", "discourse"),
        "HYPOTHESIS",
    ),
}


@dataclass(frozen=True)
class Selection:
    candidate: str | None
    status: str
    probe: object = None
    rejected: tuple = ()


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
    evidence=None,
    complete=False,
    outcomes=None,
):
    spec = CONTRACTS.get(family)
    if spec is None:
        if (
            not isinstance(family, str)
            or not family.isascii()
            or not family.isidentifier()
            or site not in (None, family)
        ):
            raise ValueError("INVALID_SEMANTIC_SITE")
        axis = Axis.__members__.get(family.upper())
        if axis is None or family.lower() in CONTRACTS:
            return Selection(None, "UNRESOLVED")
        spec = Contract(axis, (family,), "CANDIDATE")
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
    domain = reduce_domain(ids, evidence or {}, complete=complete)

    def result(candidate, status, probe=None):
        return Selection(candidate, status, probe, domain.rejected)

    if not domain.candidates and domain.rejected:
        return result(None, "NO_ALTERNATIVE")
    if domain.proven and spec.status == "CANDIDATE":
        return result(domain.answer, "STRUCTURAL")
    ids = domain.candidates
    if outcomes is not None and len(ids) > 1 and all(key in outcomes for key in ids):
        if len({digest(outcomes[key]) for key in ids}) == 1:
            return result(None, "IRRELEVANT")
    values = dict(items)
    labels = tuple(values[k] for k in ids)
    if len(ids) < 2 or len({digest(v) for v in labels}) != len(labels):
        return result(None, "UNRESOLVED")
    if selector is None:
        return result(None, "UNRESOLVED")
    probe, value = ask(
        selector,
        source,
        span,
        text,
        spec.axis,
        labels,
        slot=slot,
        grounds=(family, *grounds),
        candidate_ids=ids,
        offset=offset,
    )
    if value is None:
        return result(None, "PROTOCOL_ERROR", probe)
    if value in {"0", "?"}:
        return result(None, "REJECTED" if value == "0" else "UNRESOLVED", probe)
    return result(ids[int(value) - 1], spec.status, probe)
