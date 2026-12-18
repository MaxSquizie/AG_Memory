from .grammar import ALTERNATIVE
from .grammar import universal
from dataclasses import dataclass, replace

from ah.russian_grammar.rules import attribute_agrees

from .compiler import Compiled, Reading, compile_prefix
from .constraints import TableFactor
from .prefix_pairs import Arc, PrefixPairs, finite


@dataclass(frozen=True, slots=True)
class Scope:
    operator: str
    markers: tuple[int, ...]
    clauses: tuple[int, ...]
    binder: int | None = None
    subject: int | None = None
    negation: int | None = None
    tree: object | None = None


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


def nominal_clause(prefix, narrow, choose=None):
    domains = prefix.domains
    if len(domains) < 2:
        return None
    left = tuple(
        f
        for f in domains[0]
        if not f.correction and ((f.case == "nomn" and f.pos in {"NOUN", "NPRO"}) or f.open_nominal)
    )
    if not left:
        return None
    chosen = {("morph", 0): left}
    start = 1
    if prefix.tokens[start].surface in {"—", "–", "-"}:
        chosen["morph", start] = domains[start]
        start += 1
    if start < len(domains) and (particle := marker(domains[start], "это", "PRCL")):
        chosen["morph", start] = (particle,)
        start += 1
    elif start == 1:
        if any(finite(f) for group in domains[1:] for f in group):
            return None
        chosen["morph", 0] = tuple(
            f
            for f in left
            if f.pos == "NPRO"
            and f.person in {"1per", "2per", "3per"}
            and f.grammemes.intersection({"1per", "2per", "3per"})
        )
    implicit = start == 1 and not chosen["morph", 0]
    if implicit and choose:
        chosen["morph", 0] = tuple(f for f in left if f.pos == "NOUN")
    root = len(domains) - 1
    if start > root or not chosen["morph", 0]:
        return None
    chosen["morph", root] = tuple(
        f for f in domains[root] if f.pos == "NOUN" and f.case == "nomn" and not f.correction
    )
    factors = []
    for i in range(start, root):
        chosen["morph", i] = tuple(f for f in domains[i] if f.pos in {"ADJF", "PRTF"} and not f.correction)
        factors.append(
            TableFactor(
                (("morph", i), ("morph", root)),
                ((a, b) for a in chosen["morph", i] for b in chosen["morph", root] if attribute_agrees(a, b)),
            )
        )
    if not all(chosen.values()):
        return None
    if implicit and choose(0, root, "predication", "Does the second noun phrase predicate a class or identity of the first, with a zero copula?", ("Nominal assertion", "Single noun phrase or fragment")) != 0:
        return
    compiled = Compiled(chosen, tuple(factors), prefix.versions, ())
    solved = compiled.solve()
    if solved.count > 1 and narrow:
        solved = narrow(prefix.tokens, compiled, solved)
    if solved.count != 1:
        return None
    supports = solved.supports()
    forms = tuple(next(iter(supports["morph", i])) for i in range(len(domains)))
    edges = [Arc(root, 0, "nsubj", forms[root], forms[0], "nominal_predication")]
    edges.extend(
        Arc(root, i, "cop", forms[root], forms[i], "nominal_link")
        for i in range(1, start)
        if forms[i].pos == "PRCL"
    )
    edges.extend(Arc(root, i, "amod", forms[root], forms[i], "attribute_agreement") for i in range(start, root))
    return Reading(forms, tuple(edges), (root,), ()), Scope("ATOM", tuple(range(1, start)), (root,))


def compose(prefix, narrow=None, choose=None):
    domains = prefix.domains
    conjunction = marker(domains[0], "а", "CONJ")
    if conjunction and any(any(finite(v) for v in group) for group in domains[1:]):
        part = clause(prefix, list(range(1, len(domains))), narrow)
        if part:
            local, edges, root = part
            if any(a.label == "nsubj" for a in edges):
                return Reading((conjunction, *local.values()), edges, (root,), ()), Scope("ATOM", (0,), (root,))
    nominal = nominal_clause(prefix, narrow, choose)
    if nominal:
        return nominal
    forms = {}
    start = 0
    binder = subject = negation = None
    if marker(domains[0], "не", "PRCL") and len(domains) > 1:
        start = 1
    if any(universal(v) for v in domains[start]):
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
        links=[(i,f) for i,d in enumerate(domains) for f in d if f.pos=="CONJ" and f.lemma in ({"и"} | ALTERNATIVE) and not f.correction]
        if len({v.lemma for _,v in links})>1:
            return None
        if links and links[0][1].lemma!="и":
            operator="OR"
        separators=[i for i,_ in links]
        if not separators and binder is None:
            return None
        markers = tuple(separators)
        for i,f in links:
            forms[i]=f
    roots = []
    arcs = []
    for stop in [*separators, len(domains)]:
        indices = list(range(start, stop))
        if not indices:
            return None
        if roots and operator in {"AND","OR"} and subject is not None and any(finite(v) for v in domains[start]):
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
            if universal(v) and attribute_agrees(v, forms[subject])
        ]
        if len(options) != 1:
            return None
        forms[binder] = options[0]
    reading = Reading(tuple(forms[i] for i in range(len(domains))), tuple(arcs), tuple(roots), ())
    return reading, Scope(
        operator, markers, tuple(roots), binder, subject if binder is not None else None, negation
    )
