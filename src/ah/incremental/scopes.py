from dataclasses import dataclass, replace

from ah.russian_grammar.rules import attribute_agrees

from .compiler import Compiled, Reading, compile_prefix
from .constraints import TableFactor
from .grammar import ALTERNATIVE, JOINT, LOGICAL, universal
from .prefix_pairs import Arc, PrefixPairs, finite
from .probe_templates import Axis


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
    return restore_clause(compiled, solved, indices)


def restore_clause(compiled, solved, indices):
    reading = compiled.reading({k: next(iter(v)) for k, v in solved.supports().items()})
    from .analytic import Future

    forms = tuple(
        replace(f, auxiliary=indices[f.auxiliary]) if isinstance(f, Future) else f
        for f in reading.morphology
    )
    arcs = tuple(replace(a, head=indices[a.head], dependent=indices[a.dependent],
                         head_reading=forms[a.head], dependent_reading=forms[a.dependent])
                 for a in reading.arcs)
    return dict(zip(indices, forms, strict=True)), arcs, indices[reading.roots[0]]


def nominal_assertion(choose, root):
    return choose(0, root, "predication", Axis.PREDICATION,
                  ("Nominal assertion", "Single noun phrase or fragment"))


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
    if implicit and nominal_assertion(choose, root) != 0:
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


def next_clause(prefix, indices, subject, forms, narrow, choose, inherited_only):
    """Prove a subject exists in each competing clause before asking about it."""
    from .compiler import Attachment
    from .probes import describe, restrict

    choices = []
    for shared in (True, False):
        if not shared and inherited_only:
            continue
        selected = [subject, *indices] if shared else indices
        local = PrefixPairs()
        for i in selected:
            local.append(
                prefix.tokens[i], (forms[i],) if i in forms else prefix.domains[i]
            )
        compiled = compile_prefix(local, closed=True)
        if shared:
            # The borrowed subject already owns its modifiers in the first
            # clause. It cannot absorb words from across the coordinator.
            for j in range(1, len(selected)):
                key = ("head", j)
                allowed = tuple(
                    v
                    for v in compiled.domains[key]
                    if not isinstance(v, Attachment) or v.arc.head != 0
                )
                if len(allowed) != len(compiled.domains[key]):
                    compiled = restrict(compiled, key, allowed)
        for j in range(1 if shared else len(selected)):
            key = ("head", j)
            possible = tuple(
                v
                for v in compiled.domains[key]
                if isinstance(v, Attachment) and v.arc.label == "nsubj"
            )
            if not possible:
                continue
            branch = restrict(compiled, key, possible)
            result = branch.solve()
            if result.exists:
                choices.append((selected[j], selected, local, branch, result))
    if not choices:
        return
    # A predicate sense can determine government and eliminate a whole
    # subject alternative. Apply its selection to every supported branch.
    for i in indices:
        if len(choices) < 2 or not choose:
            break
        variants = [
            result.supports()["morph", selected.index(i)]
            for _, selected, _, _, result in choices
        ]
        lemmas = sorted({f.lemma for vs in variants for f in vs})
        if len(lemmas) < 2 or not all(finite(f) for vs in variants for f in vs):
            continue
        pick = choose(i, i, "morphology", Axis.MORPHOLOGY, tuple(lemmas))
        if pick is None:
            return
        surviving = []
        for (actor, selected, local, branch, _), vs in zip(
            choices, variants, strict=True
        ):
            values = tuple(f for f in vs if f.lemma == lemmas[pick])
            if values:
                branch = restrict(branch, ("morph", selected.index(i)), values)
                surviving.append((actor, selected, local, branch, branch.solve()))
        choices = surviving
    index = 0
    if len(choices) > 1:
        if not choose:
            return
        index = choose(
            subject,
            indices[-1],
            "subject_distribution",
            Axis.SHARED_SUBJECT,
            tuple(describe(prefix.tokens, j) for j, *_ in choices),
        )
        if index is None:
            return
    _, selected, local, branch, result = choices[index]
    if narrow:
        result=narrow(local.tokens,branch,result,indices=selected)
    if result.count==1:
        return restore_clause(branch,result,selected)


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
    links=[(i,f) for i,d in enumerate(domains) for f in d if f.pos=="CONJ" and f.lemma in LOGICAL and not f.correction]
    if len({v.lemma in JOINT for _,v in links})>1:
        return None
    if links and links[0][1].lemma in ALTERNATIVE:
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
        if roots:
            from .analytic import Future
            previous = forms[roots[-1]]
            if (isinstance(previous, Future)
                    and any(v.pos == "INFN" for i in indices for v in domains[i])
                    and not any(finite(v) for i in indices for v in domains[i])):
                indices.insert(0, previous.auxiliary)
            part = next_clause(prefix, indices, subject, forms, narrow, choose,
                               binder is not None or indices[0] < start)
        else:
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
        if roots and sources[0] == subject:
            edges = tuple(replace(a,rule="shared_subject") if a.label=="nsubj" else a for a in edges)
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
