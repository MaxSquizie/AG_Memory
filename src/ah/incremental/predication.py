from dataclasses import replace
from .compiler import Compiled, Reading
from .constraints import TableFactor
from .diagnostics import issue
from .groups import Region
from .prefix_pairs import Arc, finite
from .scopes import Scope


def agrees(subject, predicate):
    return subject.number == predicate.number and (
        subject.number == "plur"
        or not predicate.gender
        or subject.gender == predicate.gender
    )


def short_link(predicate, dependent):
    if dependent.pos in {"NPRO", "NOUN"}:
        if dependent.case == "nomn" and agrees(dependent, predicate):
            return "nsubj:pass" if predicate.pos == "PRTS" else "nsubj"
        if dependent.case == "ablt":
            return "obl"
    if dependent.pos == "ADVB":
        return "advmod"
    if dependent.pos == "PRCL" and dependent.lemma == "не":
        return "neg"


def short_predicate(prefix, narrow):
    domains = prefix.domains
    if len(domains) < 2 or any(
        finite(f) and not f.correction for domain in domains for f in domain
    ):
        return
    roots = [i for i, d in enumerate(domains) if any(f.pos in {"ADJS", "PRTS"} and not f.correction for f in d)]
    if len(roots) != 1:
        return
    root = roots[0]
    subjects = [
        i
        for i, d in enumerate(domains)
        if i != root and any(f.pos in {"NPRO", "NOUN"} and f.case == "nomn" and not f.correction for f in d)
    ]
    if len(subjects) != 1:
        return
    subject = subjects[0]
    chosen = {}
    for i, domain in enumerate(domains):
        if i == root:
            forms = [f for f in domain if f.pos == "ADJS" or (f.pos == "PRTS" and f.voice == "pssv")]
        elif i == subject:
            forms = [f for f in domain if f.pos in {"NPRO", "NOUN"} and f.case == "nomn"]
        else:
            forms = [
                f
                for f in domain
                if f.pos == "ADVB"
                or (f.pos in {"NOUN", "NPRO"} and f.case == "ablt")
                or (f.pos == "PRCL" and f.lemma == "не" and i + 1 == root)
            ]
        chosen["morph", i] = tuple(f for f in forms if not f.correction)
    if not all(chosen.values()):
        return
    keys = (("morph", subject), ("morph", root))
    constraint = TableFactor(keys, ((s, p) for s in chosen[keys[0]] for p in chosen[keys[1]] if agrees(s, p)))
    compiled = Compiled(chosen, (constraint,), prefix.versions, ())
    solved = compiled.solve()
    if solved.count > 1:
        solved = narrow(prefix.tokens, compiled, solved)
    if solved.count != 1:
        return
    supports = solved.supports()
    forms = tuple(next(iter(supports["morph", i])) for i in range(len(domains)))
    arcs = []
    for i, f in enumerate(forms):
        if i == root:continue
        label=short_link(forms[root],f)
        if not label:return
        arcs.append(Arc(root, i, label, forms[root], f, "short_predication"))
    return Reading(forms, tuple(arcs), (root,), ()), Scope("ATOM", (), (root,))


def modal_regions(prefix):
    for i, domain in enumerate(prefix.domains):
        viable = [f for f in domain if not f.correction]
        if not viable:
            continue
        if any(f.pos == "VERB" and f.mood == "impr" for f in viable) and not any(finite(f) for f in viable):
            yield Region("command", (i,), i)
        if any(f.pos == "PRCL" and f.lemma in {"бы", "б"} for f in viable):
            yield Region("conditional", tuple(range(len(prefix.tokens))), i)
    if (
        len(prefix.tokens) == 1
        and any(f.pos == "NOUN" and f.case == "nomn" for f in prefix.domains[0])
        and not any(finite(f) for f in prefix.domains[0])
    ):
        yield Region("nominal_fragment", (0,), 0)
