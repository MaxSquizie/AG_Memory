from .probe_templates import Axis
from .grammar import ADDITIVE, ALTERNATIVE, CONTRAST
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
                Axis.MORPHOLOGY,
                tuple(dict(lemma=k[0], part_of_speech=k[1], case=k[2]) for k in groups),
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
    ans = 2 if len(options) == 3 else choose(
        i, i + 1, "comparison", Axis.SCALE, options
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


def coordinated(prefix, choose, regions):
    from dataclasses import replace

    from .prefix_pairs import PrefixPairs

    tokens, domains = prefix.tokens, prefix.domains
    if len(tokens) < 6 or not any(
        f.case == "nomn" and f.pos in {"NOUN", "NPRO"} for f in domains[0]
    ):
        return
    pairs, markers, links = [], [], []
    i = 1
    while i + 1 < len(tokens):
        if not any(f.pos == "COMP" and not f.correction for f in domains[i]):
            return
        if not any(f.case == "gent" and not f.correction for f in domains[i + 1]):
            return
        pairs.append((0, i, i + 1))
        i += 2
        if i == len(tokens):
            break
        if tokens[i].surface == ",":
            markers.append(i)
            i += 1
        if i < len(tokens):
            link = next(
                (
                    f
                    for f in domains[i]
                    if f.pos == "CONJ"
                    and not f.correction
                    and f.lemma in ADDITIVE | ALTERNATIVE | CONTRAST
                ),
                None,
            )
            if link:
                links.append((i, link))
                markers.append(i)
                i += 1
        if not markers or markers[-1] != i - 1:
            return
    if i != len(tokens) or not links or markers[-1] >= pairs[-1][1]:
        return
    logic = {"OR" if f.lemma in ALTERNATIVE else "AND" for _, f in links}
    if len(logic) != 1:
        return
    forms = {i: domains[i][0] for i in markers}
    forms.update(links)
    arcs, roots, parts = [], [], []
    for indices in pairs:
        local = PrefixPairs()
        for j in indices:
            local.append(tokens[j], (forms[j],) if j in forms else domains[j])
        sub = []

        def select(a, b, slot, question, options, indices=indices):
            return choose(indices[a], indices[b], slot, question, options)

        result = compare(local, select, sub)
        if not result:
            return
        reading, _ = result
        forms.update(zip(indices, reading.morphology))
        roots.append(indices[1])
        arcs.extend(
            replace(a, head=indices[a.head], dependent=indices[a.dependent])
            for a in reading.arcs
        )
        parts.append(
            Region(
                "comparison",
                indices,
                indices[1],
                evidence=(*sub[0].evidence[:2], 0, indices[2]),
            )
        )
    regions.extend(parts)
    if any(f.lemma in CONTRAST for _, f in links):
        regions.append(
            Region("contrast", tuple(markers), roots[0], evidence=tuple(roots))
        )
    return Reading(
        tuple(forms[j] for j in range(len(tokens))), tuple(arcs), tuple(roots), ()
    ), Scope(logic.pop(), tuple(markers), tuple(roots))


def comparison_answer(session, turn, step, active):
    from .recall import Match

    from .recall import anchored

    predicates=[i for i,domain in enumerate(step.domains) if any(finite(f) and not f.correction for f in domain)]
    if len(predicates)>1:
        return ()
    kept=[j for j in range(len(step.tokens)) if j not in predicates]
    if len(kept)!=3:
        return ()
    tokens=[step.tokens[j] for j in kept]
    domains=[step.domains[j] for j in kept]
    if not any(f.pos == "COMP" and not f.correction for f in domains[1]):
        return ()
    gaps = [
        i
        for i in (0, 2)
        if any(
            f.pos == "NPRO" and f.lemma in {"кто", "что"} and not f.correction
            for f in domains[i]
        )
    ]
    if len(gaps) != 1:
        return ()
    gap = gaps[0]
    known = 2 - gap
    cases = ("nomn", None, "gent")
    if not all(
        any(f.case == cases[i] and not f.correction for f in domains[i]) for i in (0, 2)
    ):
        return ()
    ledger = session.store.ledger
    hits = []
    for sid in sorted(ledger.paths()):
        support = ledger.data["supports"][sid]
        uid = support["conclusion_ref"]
        if uid not in active or support.get("discourse_scope", "default") != turn.scope:
            continue
        node = ledger.data["nodes"][uid]
        prop = node.get("proposition", {})
        if (
            node.get("function_id")
            or not node.get("polarity", True)
            or prop.get("modality")
        ):
            continue
        tag = tuple(support.get("source_tag") or ())
        if len(tag) != 2:
            continue
        snapshot=session.binding.input_snapshot(*tag) or {}
        if predicates:
            evidence=snapshot.get("frontier_evidence",{})
            if not evidence.get("forms"):
                continue
            predicate=anchored({"mention_ref":node.get("source_ref")},evidence)
            if not predicate or not any(finite(f) and not f.correction and f.lemma==predicate[1] and f.tense in predicate[2]
                                        for f in step.domains[predicates[0]]):
                continue
        for q in prop.get("qualifications", ()):
            if q["kind"] != "comparison" or len(q["words"]) != 3:
                continue
            if bool(predicates)!=(len(q["values"])>4):
                continue
            if predicates and (q["values"][4]!="SUBJECT" or "OBJECT" in node.get("actants",{})):
                continue
            words = [w[0] for w in q["words"]]
            if any(
                words[i].casefold() != tokens[i].surface.casefold()
                for i in (known, 1)
            ):
                continue
            from .morphology import analyzer

            if any(
                any(p.tag.POS == "NPRO" for p in analyzer().parse(words[i]))
                for i in (0, 2)
            ):
                continue
            evidence = snapshot.get("text", "")
            hits.append(
                Match(
                    uid,
                    sid,
                    tag,
                    turn.scope,
                    ((("SUBJECT" if gap == 0 else "COMPARISON"), words[gap], uid),),
                    evidence,
                )
            )
    return tuple(hits)


def correlation(step):
    domains = step.domains
    if len(domains) < 7 or not any(
        f.pos == "CONJ" and f.lemma == "чем" for f in domains[0]
    ):
        return
    cuts = [
        i
        for i in range(3, len(domains) - 3)
        if step.tokens[i].surface == ","
        and any(f.pos == "CONJ" and f.lemma == "тем" for f in domains[i + 1])
    ]
    if len(cuts) != 1:
        return
    cut = cuts[0]
    parts = []
    for start, stop in ((1, cut), (cut + 2, len(domains))):
        heads = [
            i
            for i in range(start, stop)
            if any(finite(f) and not f.correction for f in domains[i])
        ]
        if len(heads) != 1 or not any(
            f.pos == "COMP" and not f.correction for f in domains[start]
        ):
            return
        parts.append(
            {
                "degree": step.tokens[start].surface,
                "predicate": step.tokens[heads[0]].surface,
                "span": (step.tokens[start].start, step.tokens[stop - 1].end),
            }
        )
    return parts


def parallel_comparison(prefix, choose, regions, ordinary):
    """Match the standard to a position in the overt predicate, without asserting a second event."""
    from .scopes import clause
    from .probes import describe
    from .probe_templates import form_rows
    from .grammar import ROLES
    from ah.russian_grammar.comparatives import _comparisons
    from ah.russian_grammar.rules import known_forms, attribute_agrees
    from .costs import charge

    tokens, domains = prefix.tokens, prefix.domains
    if not any(f.pos == "COMP" and not f.correction for ds in domains for f in ds):
        return
    if not any(finite(f) for ds in domains for f in ds):
        return
    candidates = []
    for degree, lemma, group in _comparisons(
        tokens,
        [known_forms(t.surface) for t in tokens],
        256,
        marked_cases=("nomn", "accs"),
    ):
        if not group or group.end != len(tokens) or degree < 2:
            continue
        if any(link.role not in {"attribute", "possessive"} for _, link in group.extra):
            continue
        base = clause(prefix, list(range(degree)))
        if not base:
            continue
        forms, edges, root = base
        if not any(a.label == "nsubj" and a.head == root for a in edges):
            continue
        standard = group.noun
        variants = {
            degree: tuple(
                f
                for f in domains[degree]
                if f.pos == "COMP" and f.lemma == lemma and not f.correction
            ),
            standard: tuple(
                f
                for f in domains[standard]
                if f.lemma == group.lemma
                and f.case == group.case
                and f.pos in {"NOUN", "NPRO"}
                and not f.correction
            ),
        }
        for j, link in group.extra:
            variants[j] = tuple(
                f
                for f in domains[j]
                if f.lemma == link.lemma and f.pos == "ADJF" and not f.correction
            )
        for j in range(degree + 1, group.start):
            variants[j] = tuple(
                f for f in domains[j] if f.pos in {None, "CONJ"} and not f.correction
            )
        for vs in product(*variants.values()):
            charge("structure")
            selected = {**forms, **dict(zip(variants, vs, strict=True))}
            if not all(
                attribute_agrees(selected[j], selected[standard])
                for j, _ in group.extra
            ):
                continue
            for edge in edges:
                if edge.head != root or edge.label not in {"nsubj", "obj"}:
                    continue
                if group.case != "gent" and edge.dependent_reading.case != group.case:
                    continue
                candidates.append(
                    (
                        tuple(selected[j] for j in range(len(tokens))),
                        edges,
                        root,
                        degree,
                        standard,
                        edge,
                        group.extra,
                    )
                )
    if not candidates:
        return
    if ordinary:
        degree = candidates[0][3]
        kind = choose(
            degree,
            len(tokens) - 1,
            "comparison",
            Axis.SCALE,
            ("Standard of comparison", "Separate dependent of the predicate"),
        )
        if kind == 1:
            return False
        if kind is None:
            return
    for j in range(len(tokens)):
        choices = tuple(dict.fromkeys(row[0][j] for row in candidates))
        if len(choices) > 1:
            picked = choose(j, j, "morphology", Axis.MORPHOLOGY, form_rows(choices))
            if picked is None:
                return
            candidates = [row for row in candidates if row[0][j] == choices[picked]]
    positions = tuple(dict.fromkeys(row[5] for row in candidates))
    if len(positions) > 1:
        picked = choose(
            candidates[0][3],
            len(tokens) - 1,
            "comparison_position",
            Axis.ELLIPSIS,
            tuple(
                f"{ROLES[a.label]}: {describe(tokens, a.dependent)}" for a in positions
            ),
        )
        if picked is None:
            return
        candidates = [row for row in candidates if row[5] == positions[picked]]
    if len(set(candidates)) != 1:
        return
    forms, edges, root, degree, standard, slot, extra = candidates[0]
    arcs = [
        *edges,
        Arc(root, degree, "advmod", forms[root], forms[degree], "comparison_degree"),
        Arc(root, standard, "obl", forms[root], forms[standard], "comparison_standard"),
    ]
    arcs.extend(
        Arc(standard, j, "amod", forms[standard], forms[j], "attribute_agreement")
        for j, _ in extra
    )
    regions.append(
        Region(
            "comparison",
            (slot.dependent, degree, standard),
            root,
            evidence=(
                forms[degree].lemma,
                "UNKNOWN",
                slot.dependent,
                standard,
                ROLES[slot.label],
                root,
            ),
        )
    )
    return Reading(forms, tuple(arcs), (root,), ()), Scope("ATOM", (), (root,))
