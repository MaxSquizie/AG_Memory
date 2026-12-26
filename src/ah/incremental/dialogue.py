from .grammar import QUESTIONS, adjunct_role
from dataclasses import dataclass, replace

from ah.model import ActantRole
from ah.perception.contracts import (
    ActantCandidate,
    PredicateCandidate,
    QueryCandidate,
    QueryMode,
)

from .compiler import Attachment
from .constraints import TableFactor


@dataclass(frozen=True, slots=True)
class Turn:
    source: str
    speaker: str | None = None
    addressee: str | None = None
    scope: str = "default"
    reply_to: str | None = None
    event_point: int | None = None
    time_anchor: str | None = None
    reply_span: tuple[int, int] | None = None
    original: str | None = None
    previous_source: str | None = None
    previous_span: tuple[int,int] | None = None
    replacement: tuple[str,int,int] | None = None
    function: str = "AUTO"
    relation: str = "NONE"
    confidence: float | None = None
    source_revision: int = 1

    def __post_init__(self):
        if type(self.source_revision) is not int or self.source_revision < 1:
            raise ValueError("Invalid source revision")
        if self.confidence is not None and not 0<=self.confidence<=1:
            raise ValueError("Invalid confidence")
        if self.relation!="NONE" and not self.previous_source:
            raise ValueError("Missing relation target")
        if self.reply_span is not None and (not self.reply_to or not 0 <= self.reply_span[0] < self.reply_span[1]):
            raise ValueError("Invalid reply address")
        if self.event_point is not None and type(self.event_point) is not int:
            raise ValueError("Invalid event point")


@dataclass(frozen=True, slots=True)
class QuestionExpectation:
    turn: Turn
    query: QueryCandidate
    span: tuple[int, int]
    state: str = "OPEN"
    answers: tuple[tuple[str, int, int], ...] = ()
    blocks_frontier: bool = False
    excerpt: str = ""
    alternatives: tuple[QueryCandidate, ...] = ()


def question_constraints(compiled):
    factors = list(compiled.factors)
    for i in range(len(compiled.versions)):
        key = "head", i
        choices = [
            v
            for v in compiled.domains[key]
            if isinstance(v, Attachment)
            and v.arc.dependent_reading.lemma in {"что", "кто"}
            and v.arc.dependent_reading.pos == "NPRO"
            and v.arc.label in {"nsubj", "obj"}
        ]
        if choices:
            factors.append(TableFactor((key,), ((v,) for v in choices)))
    return replace(compiled, factors=tuple(factors))


def question(turn, tokens, reading, text):
    if len(reading.roots) != 1:
        return
    (root,) = reading.roots
    roles = {"nsubj": ActantRole.SUBJECT, "obj": ActantRole.OBJECT, "nsubj:pass": ActantRole.OBJECT}
    passive = any(a.head == root and a.label == "nsubj:pass" for a in reading.arcs)
    gaps = []
    filled = []
    for arc in reading.arcs:
        if (passive and arc.head == root and arc.label == "obl"
                and arc.dependent_reading.lemma == "кто" and arc.dependent_reading.case == "ablt"
                and not any(a.head == arc.dependent and a.label == "case" for a in reading.arcs)):
            gaps.append(ActantRole.SUBJECT)
            continue
        if arc.label == "aux" and arc.head == root:
            continue
        if arc.label == "advmod" and arc.head == root:
            role = QUESTIONS.get(arc.dependent_reading.lemma)
            if role:
                gaps.append(role)
                continue
        if arc.label not in roles or arc.head != root:
            return None
        form = arc.dependent_reading
        if form.pos == "NPRO" and form.lemma in {"что", "кто"}:
            gaps.append(roles[arc.label])
        else:
            filled.append(ActantCandidate(roles[arc.label], tokens[arc.dependent].surface, form.lemma))
    if len(set(gaps)) != len(gaps):
        return None
    query = QueryCandidate(
        PredicateCandidate(tokens[root].surface, reading.morphology[root].lemma),
        tuple(filled),
        requested_roles=tuple(gaps),
        query_mode=QueryMode.FILL_ROLE if gaps else QueryMode.EXISTS,
    )
    start, end = tokens[0].start, tokens[-1].end
    return QuestionExpectation(turn, query, (start, end), excerpt=text[start:end])


def relative_answer(prefix):
    from .scopes import clause

    if len(prefix.tokens) < 4 or prefix.tokens[1].surface != ",":
        return None
    if len(prefix.domains[1]) != 1:
        return None
    parsed = clause(prefix, [0, *range(3, len(prefix.tokens))])
    if not parsed:
        return None
    forms, arcs, root = parsed
    if not any(a.dependent == 0 and a.label == "obj" for a in arcs):
        return None
    if not any(a.label == "nsubj" for a in arcs) or any(a.label not in {"obj", "nsubj", "advmod"} for a in arcs):
        return None
    matches = [
        f
        for f in prefix.domains[2]
        if f.lemma == "который"
        and f.case == "accs"
        and f.number == forms[0].number
        and (f.number == "plur" or f.gender == forms[0].gender)
    ]
    if len(matches) != 1:
        return None
    forms[1] = prefix.domains[1][0]
    forms[2] = matches[0]
    return tuple(forms[i] for i in range(len(forms))), arcs, root


def match_answer(turn, prefix, questions):
    if not turn.speaker or not turn.addressee:
        return ()
    relative = relative_answer(prefix) if len(prefix.tokens) > 1 else None
    if len(prefix.tokens) != 1 and relative is None:
        return ()
    result = []
    for item in questions:
        target = item.turn
        if turn.reply_to is not None and turn.reply_to != target.source:
            continue
        if turn.reply_span is not None and turn.reply_span != item.span:
            continue
        if item.state != "OPEN" and not turn.reply_to:
            continue
        if (target.speaker, target.addressee, target.scope) != (turn.addressee, turn.speaker, turn.scope):
            continue
        if (
            item.alternatives
            or len(item.query.requested_roles) != 1
        ):
            continue
        (role,) = item.query.requested_roles
        if role not in {ActantRole.SUBJECT, ActantRole.OBJECT}:
            if len(prefix.tokens) == 1:
                result.extend((item, f) for f in prefix.domains[0] if adjunct_role(f) == role)
            continue
        case = "accs" if role == ActantRole.OBJECT else "nomn"
        for form in prefix.domains[0]:
            if form.pos == "NOUN" and form.case == case:
                if relative is None or form == relative[0][0]:
                    result.append((item, form))
    return tuple(result)


def alternative_question(turn, prefix, text):
    from .scopes import clause, marker
    from .compiler import Reading

    split = [i for i, d in enumerate(prefix.domains) if marker(d, "или", "CONJ")]
    if not split:
        return
    start = 0
    variants = []
    for end in (*split, len(prefix.tokens)):
        ids = tuple(range(start, end))
        if not ids:
            return
        local = clause(prefix, ids)
        if not local:
            return
        forms, arcs, root = local
        if not any(a.label == "nsubj" for a in arcs):
            return
        reading = Reading(tuple(forms.get(i) for i in range(len(prefix.tokens))), arcs, (root,), ())
        item = question(turn, prefix.tokens, reading, text)
        if not item:
            return
        variants.append(item.query)
        start = end + 1
    return replace(item, query=variants[0], alternatives=tuple(variants))
