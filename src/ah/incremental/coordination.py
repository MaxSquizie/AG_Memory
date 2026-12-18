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
    if not separators:
        return
    k = separators[-1]
    left, right = k-1, k+1
    if left < 0 or right >= len(domains):
        return
    joins = set(separators)
    while left >= 2 and (left-1 in joins or prefix.tokens[left-1].surface == ","):
        joins.add(left-1)
        left -= 2
    if min(joins) != left+1:
        return
    members = tuple(range(left,right+1,2))
    roots = [i for i, d in enumerate(domains) if any(finite(f) and not f.correction for f in d)]
    if len(roots) != 1 or left <= roots[0] <= right:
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
    regions.append(Region("series", tuple(range(left, right + 1)), left, root, tuple(sorted({a.pos for a, b in pairs}))))
    others = [i for i in range(len(domains)) if i != root and not left <= i <= right]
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
    extra = {}
    for j in members[1:-1]:
        candidates = tuple(v for v in domains[j] if not v.correction and v.case == a.case and v.pos == a.pos
                           and (role != "amod" or attribute_agrees(v, other)))
        if not candidates:
            return
        selected = 0 if len(candidates) == 1 else choose(
            j, j, "morphology", "Which form fits the coordinated group?",
            tuple(f"{v.lemma} ({', '.join(sorted(v.grammemes))})" for v in candidates))
        if selected is None:
            return
        extra[j] = candidates[selected]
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
    for j, form in extra.items():
        forms[j] = form
        arcs.append(Arc(left, j, "conj", a, form, "series"))
    for j in sorted(joins - {k}):
        forms[j] = marker(domains[j], "и", "CONJ") or domains[j][0]
        arcs.append(Arc(left, j, "punct" if prefix.tokens[j].surface == "," else "cc", a, forms[j], "series"))
    if others:
        forms[others[0]] = other
        arcs.append(Arc(root, others[0], remainder, verb, other, "series"))
    return Reading(tuple(forms[i] for i in range(len(domains))), tuple(arcs), (root,), ()), Scope(
        "ATOM", tuple(sorted(joins)), (root,)
    )
