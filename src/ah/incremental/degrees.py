from itertools import product

from ah.russian_grammar.rules import subject_agrees

from .compiler import Reading
from .groups import Region
from .prefix_pairs import Arc, finite
from .scopes import Scope


def compare(prefix, choose, regions):
    domains = prefix.domains
    if len(domains) not in {3, 4}:
        return
    candidates = []
    for i, domain in enumerate(domains[:-1]):
        properties = [f for f in domain if f.pos == "COMP" and not f.correction]
        standards = [
            f
            for f in domains[i + 1]
            if f.pos in {"NOUN", "NPRO"} and f.case == "gent" and not f.correction
        ]
        if not properties or not standards:
            continue
        remaining = [k for k in range(len(domains)) if k not in {i, i + 1}]
        for subject in remaining:
            subjects = [
                f
                for f in domains[subject]
                if f.pos in {"NOUN", "NPRO"} and f.case == "nomn" and not f.correction
            ]
            root = next((k for k in remaining if k != subject), i)
            verbs = (
                [f for f in domains[root] if finite(f) and not f.correction]
                if root != i
                else [None]
            )
            for a, b, c, v in product(properties, standards, subjects, verbs):
                if v and not subject_agrees(c, v):
                    continue
                forms = {i: a, i + 1: b, subject: c}
                if v:
                    forms[root] = v
                candidates.append((forms, i, root, subject))
    if not candidates:
        return
    for i in range(len(domains)):
        groups = {}
        for candidate in candidates:
            form = candidate[0][i]
            groups.setdefault((form.lemma, form.pos, form.case), []).append(candidate)
        if len(groups) > 1:
            ans = choose(
                i,
                i,
                "morphology",
                "Which form fits the comparison?",
                tuple(f"{k[0]} ({k[1]}, {k[2]})" for k in groups),
            )
            if ans is None:
                return
            candidates = list(groups.values())[ans]
    forms, i, root, subject = candidates[0]
    options = (
        "Higher degree of the named property",
        "Lower degree of the named property",
        "Undetermined direction",
    )
    if any(f.pos == "PREP" and not f.correction for f in domains[i]):
        options += ("Prepositional reading",)
    ans = choose(
        i, i + 1, "comparison", "Which comparison is supported by the text?", options
    )
    if ans is None or ans == 3:
        return
    arcs = [
        Arc(root, subject, "nsubj", forms[root], forms[subject], "comparison_subject")
    ]
    if root != i:
        arcs.append(Arc(root, i, "advmod", forms[root], forms[i], "comparison_degree"))
    arcs.append(
        Arc(root, i + 1, "obl", forms[root], forms[i + 1], "comparison_standard")
    )
    regions.append(
        Region(
            "comparison",
            (subject, i, i + 1),
            root,
            evidence=(
                forms[i].lemma,
                ("HIGHER", "LOWER", "UNKNOWN")[ans],
                subject,
                i + 1,
            ),
        )
    )
    return Reading(
        tuple(forms[j] for j in range(len(domains))), tuple(arcs), (root,), ()
    ), Scope("ATOM", (), (root,))
