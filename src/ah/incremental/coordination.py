from dataclasses import replace
from ah.russian_grammar.rules import subject_agrees, attribute_agrees
from .compiler import Reading
from .groups import Region
from .prefix_pairs import Arc, finite
from .scopes import Scope, marker


def shared_objects(reading, scope, choose, regions):
    if scope.operator not in {"AND", "OR"} or len(reading.roots) < 2:
        return reading
    arcs = list(reading.arcs)
    for root in reading.roots:
        form = reading.morphology[root]
        if form.transitivity != "tran" or any(a.label == "obj" and a.head == root for a in arcs):
            continue
        subjects = {a.dependent for a in arcs if a.label == "nsubj" and a.head == root}
        candidates = [
            a
            for a in reading.arcs
            if a.label == "obj"
            and a.dependent_reading.case == "accs"
            and any(b.head == a.head and b.label == "nsubj" and b.dependent in subjects for b in arcs)
        ]
        if len(candidates) != 1:
            continue
        obj = candidates[0]
        selected = choose(
            obj.dependent,
            obj.dependent,
            "shared",
            "Does the same object also belong to the other predicate?",
            ("Shared object", "Local object only"),
        )
        if selected is None:
            return
        if selected == 0:
            arcs.append(replace(obj, head=root, head_reading=form, rule="shared_object"))
            regions.append(Region("shared_object", (obj.head, root, obj.dependent), obj.dependent))
    return replace(reading, arcs=tuple(arcs))


def series(prefix, choose, regions):
    domains = prefix.domains
    separators = [i for i, d in enumerate(domains) if marker(d, "и", "CONJ")]
    if len(separators) != 1:
        return
    k = separators[0]
    if k == 0 or k == len(domains) - 1:
        return
    left, right = k - 1, k + 1
    roots = [i for i, d in enumerate(domains) if any(finite(f) and not f.correction for f in d)]
    if len(roots) != 1 or roots[0] in (left, right):
        return
    root = roots[0]
    pairs = [
        (a, b)
        for a in domains[left]
        for b in domains[right]
        if not a.correction
        and not b.correction
        and a.pos == b.pos
        and a.pos in {"ADJF", "NOUN", "ADVB", "NPRO"}
        and a.case == b.case
    ]
    if not pairs:
        return
    regions.append(Region("series", (left, k, right), left, root, tuple(sorted({a.pos for a, b in pairs}))))
    others = [i for i in range(len(domains)) if i not in (root, left, k, right)]
    if len(others) > 1:
        return
    possibilities = []
    for a, b in pairs:
        for verb in domains[root]:
            if not finite(verb) or verb.correction:
                continue
            if a.pos == "NOUN" and a.case == "nomn" and verb.number == "plur" and verb.person in (None, "3per"):
                role = "nsubj"
                remainder = "obj"
            elif a.pos == "NOUN" and a.case == "accs" and verb.transitivity == "tran":
                role = "obj"
                remainder = "nsubj"
            elif a.pos == "ADVB":
                role = "advmod"
                remainder = "nsubj"
            elif a.pos == "ADJF":
                role = "amod"
                remainder = "nsubj"
            else:
                continue
            if not others:
                if role == "nsubj":
                    possibilities.append((a, b, verb, role, None, None))
                continue
            for other in domains[others[0]]:
                if other.pos not in {"NOUN", "NPRO"} or other.correction:
                    continue
                if remainder == "obj" and (other.case != "accs" or verb.transitivity != "tran"):
                    continue
                if remainder == "nsubj" and (other.case != "nomn" or not subject_agrees(other, verb)):
                    continue
                if role == "amod" and not (attribute_agrees(a, other) and attribute_agrees(b, other)):
                    continue
                possibilities.append((a, b, verb, role, other, remainder))
    if not possibilities:
        return
    for pos, i in enumerate((left, right, root, None, others[0] if others else None)):
        if i is None:
            continue
        variants = list(dict.fromkeys(row[pos] for row in possibilities))
        if len(variants) > 1:
            ans = choose(
                i,
                i,
                "morphology",
                "Which form fits the coordinated group?",
                tuple(f"{f.lemma} ({', '.join(sorted(f.grammemes))})" for f in variants),
            )
            if ans is None:
                return
            possibilities = [p for p in possibilities if p[pos] == variants[ans]]
    if len(possibilities) != 1:
        return
    a, b, verb, role, other, remainder = possibilities[0]
    if role in {"obj", "nsubj"}:
        answer = choose(
            left,
            right,
            "group",
            "How does this group participate?",
            ("One group in one event", "Separate assertions"),
        )
        if answer != 0:
            return
    forms = {root: verb, k: marker(domains[k], "и", "CONJ"), left: a, right: b}
    parent = others[0] if role == "amod" else root
    arcs = [
        Arc(parent, left, role, other if role == "amod" else verb, a, "series"),
        Arc(left, k, "cc", a, forms[k], "series"),
        Arc(left, right, "conj", a, b, "series"),
    ]
    if others:
        forms[others[0]] = other
        arcs.append(Arc(root, others[0], remainder, verb, other, "series"))
    return Reading(tuple(forms[i] for i in range(len(domains))), tuple(arcs), (root,), ()), Scope(
        "ATOM", (k,), (root,)
    )
