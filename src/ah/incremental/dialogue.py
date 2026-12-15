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

    def __post_init__(self):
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
    (root,) = reading.roots
    roles = {"nsubj": ActantRole.SUBJECT, "obj": ActantRole.OBJECT}
    gaps = []
    filled = []
    for arc in reading.arcs:
        if arc.label not in roles or arc.head != root:
            return None
        form = arc.dependent_reading
        if form.pos == "NPRO" and form.lemma in {"что", "кто"}:
            gaps.append(roles[arc.label])
        else:
            filled.append(ActantCandidate(roles[arc.label], tokens[arc.dependent].surface, form.lemma))
    if len(gaps) != 1:
        return None
    query = QueryCandidate(
        PredicateCandidate(tokens[root].surface, reading.morphology[root].lemma),
        tuple(filled),
        requested_roles=tuple(gaps),
        query_mode=QueryMode.FILL_ROLE,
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
        (role,) = item.query.requested_roles
        case = "accs" if role == ActantRole.OBJECT else "nomn"
        for form in prefix.domains[0]:
            if form.pos == "NOUN" and form.case == case:
                if relative is None or form == relative[0][0]:
                    result.append((item, form))
    return tuple(result)
