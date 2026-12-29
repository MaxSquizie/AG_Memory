from dataclasses import dataclass, replace

from ah.russian_grammar.rules import attribute_agrees

from .compiler import Reading, compile_prefix
from .grammar import ALTERNATIVE, JOINT, LOGICAL, universal
from .prefix_pairs import PrefixPairs, finite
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
    from .groups import project

    local = project(prefix, indices)
    if fixed:
        for j, i in enumerate(indices):
            if i in fixed:
                local.replace_readings(j, (fixed[i],))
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


def nominal_assertion(choose, root, *, left=0):
    return choose(
        left,
        root,
        "predication",
        Axis.PREDICATION,
        ("Nominal assertion", "Single noun phrase or fragment"),
    )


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
