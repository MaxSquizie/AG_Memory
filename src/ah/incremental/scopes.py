from dataclasses import dataclass, replace

from ah.russian_grammar.rules import attribute_agrees

from .compiler import Reading, compile_prefix
from .prefix_pairs import Arc, PrefixPairs, finite


@dataclass(frozen=True, slots=True)
class Scope:
    operator: str
    markers: tuple[int, ...]
    clauses: tuple[int, ...]
    binder: int | None = None
    subject: int | None = None
    negation: int | None = None


def marker(forms, lemma, pos):
    matches = {v for v in forms if v.lemma == lemma and v.pos == pos}
    return next(iter(matches)) if len(matches) == 1 else None


def clause(prefix, indices, narrow=None, fixed=None):
    local = PrefixPairs()
    for i in indices:
        local.append(prefix.tokens[i], (fixed[i],) if fixed and i in fixed else prefix.domains[i])
    compiled = compile_prefix(local, closed=True)
    solved = compiled.solve()
    if narrow:
        solved = narrow(local.tokens, compiled, solved, indices=indices)
    if solved.count != 1:
        return None
    reading = compiled.reading({k: next(iter(v)) for k, v in solved.supports().items()})
    arcs = tuple(replace(a, head=indices[a.head], dependent=indices[a.dependent]) for a in reading.arcs)
    return dict(zip(indices, reading.morphology, strict=True)), arcs, indices[reading.roots[0]]


def compose(prefix, narrow=None):
    domains = prefix.domains
    conjunction = marker(domains[0], "а", "CONJ")
    if conjunction and any(any(finite(v) for v in group) for group in domains[1:]):
        part = clause(prefix, list(range(1, len(domains))), narrow)
        if part:
            local, edges, root = part
            if any(a.label == "nsubj" for a in edges):
                return Reading((conjunction, *local.values()), edges, (root,), ()), Scope("ATOM", (0,), (root,))
    if len(domains) == 3 and prefix.tokens[1].surface in {"—", "–", "-"}:
        left, right = ([v for v in domains[i] if v.pos == "NOUN" and v.case == "nomn"] for i in (0, 2))
        if (
            len(left) == len(right) == len(domains[1]) == 1
            and "Name" in left[0].grammemes
            and "Name" not in right[0].grammemes
            and left[0].number == right[0].number
        ):
            edge = Arc(2, 0, "nsubj", right[0], left[0], "nominal_predication")
            return Reading((left[0], domains[1][0], right[0]), (edge,), (2,), ()), Scope("ATOM", (1,), (2,))
    forms = {}
    start = 0
    binder = subject = negation = None
    if marker(domains[0], "не", "PRCL") and len(domains) > 1:
        start = 1
    if any(v.lemma == "каждый" and v.pos == "ADJF" for v in domains[start]):
        binder = start
        if start:
            negation = 0
            forms[0] = marker(domains[0], "не", "PRCL")
        start += 1
    else:
        start = 0
    operator = "AND"
    if marker(domains[0], "если", "CONJ"):
        operator = "IMPLIES"
        forms[0] = marker(domains[0], "если", "CONJ")
        start = 1
        separators = [i for i, t in enumerate(prefix.tokens) if t.surface == ","]
        if len(separators) != 1:
            return None
        (index,) = separators
        if len(domains[index]) != 1:
            return None
        forms[index] = domains[index][0]
        markers = (0,)
    else:
        separators = [i for i, d in enumerate(domains) if marker(d, "и", "CONJ")]
        if not separators and binder is None:
            return None
        markers = tuple(separators)
        for i in separators:
            forms[i] = marker(domains[i], "и", "CONJ")
    roots = []
    arcs = []
    for stop in [*separators, len(domains)]:
        indices = list(range(start, stop))
        if not indices:
            return None
        if roots and operator == "AND" and subject is not None and all(finite(v) for v in domains[start]):
            indices.insert(0, subject)
        part = clause(prefix, indices, narrow, forms)
        if part is None:
            return None
        local, edges, root = part
        if any(i in forms and forms[i] != value for i, value in local.items()):
            return None
        sources = [a.dependent for a in edges if a.label == "nsubj"]
        if len(sources) != 1:
            return None
        if binder is not None and roots and sources[0] != subject:
            return None
        subject = sources[0]
        forms.update(local)
        roots.append(root)
        arcs.extend(edges)
        start = stop + 1
    if binder is not None:
        if subject != binder + 1 or forms[subject].pos != "NOUN":
            return None
        options = [
            v
            for v in domains[binder]
            if v.lemma == "каждый" and v.pos == "ADJF" and attribute_agrees(v, forms[subject])
        ]
        if len(options) != 1:
            return None
        forms[binder] = options[0]
    reading = Reading(tuple(forms[i] for i in range(len(domains))), tuple(arcs), tuple(roots), ())
    return reading, Scope(
        operator, markers, tuple(roots), binder, subject if binder is not None else None, negation
    )
