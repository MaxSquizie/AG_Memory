from dataclasses import replace
from functools import lru_cache

from ah.russian_grammar.predication import _copula_agrees

from .compiler import Reading
from .diagnostics import issue
from .grammar import FRAMES, JOINT, LOGICAL
from .prefix_pairs import Arc
from .probe_templates import Axis, Focus, form_rows
from .probes import ask, describe
from .scopes import Scope
from .slots import validate_slots


def projected_edge(edge):
    h, label = edge
    return h, label if label == "calendar_day" else ALIASES.get(label, label)


def choose_dependencies(forest, source, text, selector):
    probes = []
    uid, start, end = source
    while selector and forest.count:
        sites = [
            (len(options), i)
            for i, options in enumerate(forest.options)
            if len({projected_edge(e) for e in options}) > 1
            and any(rel != "punct" for _, rel in options)
        ]
        if not sites:
            forms = [
                (len(ids), i)
                for i, ids in enumerate(forest.supported_forms)
                if len(ids) > 1
            ]
            if not forms:
                break
            _, i = min(forms)
            token = forest.tokens[i]
            ids = sorted(forest.supported_forms[i])
            variants = tuple(forest.forms[k][1] for k in ids)
            probe, answer = ask(
                selector,
                uid,
                (token.start, token.end),
                text[start:end],
                Focus(
                    Axis.MORPHOLOGY,
                    describe(forest.tokens, i),
                    rows=form_rows(variants),
                ),
                tuple(f.lemma for f in variants),
                slot="morphology",
                offset=start,
                grounds=("joint_dependencies", f"supported_readings={forest.count}"),
            )
            if answer in (None, "?", "0"):
                probes.append(probe)
                break
            reduced = forest.restrict_form(i, ids[int(answer) - 1])
            if not 0 < reduced.count < forest.count:
                raise ValueError("UNSUPPORTED_FORM")
            probes.append(replace(probe, reduction=(forest.count, reduced.count)))
            forest = reduced
            continue
        _, i = min(sites)
        edges = tuple(dict.fromkeys(map(projected_edge, forest.options[i])))
        token = forest.tokens[i]
        options = tuple(
            f"{rel} · {describe(forest.tokens, h - 1)}" if h else "Main predicate"
            for h, rel in edges
        )
        probe, answer = ask(
            selector,
            uid,
            (token.start, token.end),
            text[start:end],
            Focus(
                Axis.STRUCTURE,
                describe(forest.tokens, i),
                rows=tuple(
                    {
                        "dependency": rel,
                        "governing_word": describe(forest.tokens, h - 1)
                        if h
                        else "root",
                    }
                    for h, rel in edges
                ),
            ),
            options,
            slot="structure",
            offset=start,
            grounds=("joint_dependencies", f"supported_readings={forest.count}"),
        )
        if answer in (None, "?", "0"):
            probes.append(probe)
            break
        selected = edges[int(answer) - 1]
        reduced = forest.restrict_edges(
            i, frozenset(e for e in forest.options[i] if projected_edge(e) == selected)
        )
        if not 0 < reduced.count < forest.count:
            raise ValueError("UNSUPPORTED_DEPENDENCY")
        probes.append(replace(probe, reduction=(forest.count, reduced.count)))
        forest = reduced
    return forest, tuple(probes)


def unique_reading(forest):
    # Several raw annotations can encode exactly one V8 reading.
    if not forest.count or any(len(ids) != 1 for ids in forest.supported_forms):
        return
    if any(len({projected_edge(e) for e in edges}) != 1 for edges in forest.options):
        return
    root = min(forest.tops)
    forms = [None] * len(forest.tokens)
    arcs = []
    todo = [root]
    while todo:
        key = todo.pop()
        i, m = forest.forms[key[2]]
        forms[i] = m
        if key[1] == key[0] + 1:
            continue
        head, dep, label = min(forest.paths[key])
        j, n = forest.forms[dep[2]]
        if label == "advmod" and n.pos == "PRCL":
            if n.lemma != "не" or j + 1 != i:
                return
            label = "neg"
        rule = "joint_dependencies"
        if label == "obl:agent":
            label = "obl"
            rule = "passive_agent"
        elif label == "obl" and m.pos == "PRTS" and n.case == "ablt":
            rule = "passive_oblique"
        if label in ALIASES:
            rule, label = label, ALIASES[label]
        arcs.append(Arc(i, j, label, m, n, rule))
        todo.extend((head, dep))
    return Reading(
        tuple(forms),
        tuple(sorted(arcs, key=lambda a: a.dependent)),
        (forest.forms[root[2]][0],),
        (),
    )


ALIASES = {
    "calendar_day": "amod",
    "calendar_year": "amod",
    "obl:calendar": "obl",
    "flat:name": "flat",
    "appos": "flat",
    "det": "amod",
    "nummod:gov": "nummod",
    "obl:tmod": "obl",
}
ARGUMENTS = {
    "nsubj",
    "nsubj:pass",
    "obj",
    "iobj",
    "obl",
    "advmod",
    "neg",
    "cop",
    "aux:pass",
}
MODIFIERS = {"amod", "nmod", "case", "flat", "nummod", "compound"}


def projectable(forest):
    # Check a whole path without multiplying the alternatives of disjoint subtrees.
    @lru_cache(None)
    def fits(key, predicate, need_pair=False):
        if key[1] == key[0] + 1:
            return not need_pair
        for head, dep, label in forest.paths[key]:
            child = forest.forms[dep[2]][1]
            if label == "xcomp":
                parent = forest.forms[head[2]][1]
                if (
                    not predicate
                    or parent.pos != "VERB"
                    or child.pos != "INFN"
                    or parent.lemma not in FRAMES
                ):
                    continue
            elif label == "conj":
                if not dep[3] & 16 or (predicate and child.pos != "VERB"):
                    continue
            elif label == "cc":
                if child.lemma not in LOGICAL:
                    continue
            elif ALIASES.get(label, label) not in (
                ARGUMENTS | {"obl:agent"} if predicate else MODIFIERS
            ):
                continue
            if fits(head, predicate, need_pair and label != "conj") and fits(
                dep, predicate and label in {"conj", "xcomp"}
            ):
                return True
        return False

    return any(fits(key, True, not key[3] & 1) for key in forest.tops)


def project_scope(reading):
    (root,) = reading.roots
    arcs = reading.arcs
    pairs = [a for a in arcs if a.label == "conj" and a.head_reading.pos == "VERB"]
    markers = [a for a in arcs if a.label == "cc" and a.head_reading.pos == "VERB"]
    subjects = [a for a in arcs if a.label in {"nsubj", "nsubj:pass"}]
    if pairs or markers:
        if len(pairs) != 1 or len(markers) != 1 or subjects:
            return
        pair, marker = pairs[0], markers[0]
        lemma = marker.dependent_reading.lemma
        if (
            pair.head != root
            or pair.dependent != marker.head
            or lemma not in LOGICAL
            or pair.head_reading.pos != "VERB"
            or pair.dependent_reading.pos != "VERB"
        ):
            return
        reading = replace(
            reading,
            roots=(root, pair.dependent),
            arcs=tuple(a for a in arcs if a not in (pair, marker)),
        )
        scope = Scope(
            "AND" if lemma in JOINT else "OR", (marker.dependent,), reading.roots
        )
    else:
        if len(subjects) != 1 or subjects[0].head != root:
            return
        for a in arcs:
            if a.label in {"cop", "aux:pass"} and not _copula_agrees(
                a.dependent_reading, subjects[0].dependent_reading
            ):
                return
        scope = Scope("ATOM", (), (root,))
    for arc in reading.arcs:
        if arc.label in {"cc", "conj"}:
            if arc.label == "cc" and (
                arc.dependent_reading.lemma not in JOINT
                or not any(
                    a.label == "conj" and a.dependent == arc.head for a in reading.arcs
                )
            ):
                return
            if arc.label == "conj" and not any(
                a.label == "cc" and a.head == arc.dependent for a in reading.arcs
            ):
                return
            continue
        if arc.label not in (ARGUMENTS if arc.head in reading.roots else MODIFIERS):
            return
        if arc.label == "obj" and arc.dependent_reading.case in {"datv", "ablt"}:
            return
        if (
            arc.label == "amod"
            and arc.dependent_reading.pos != "ADJF"
            and "NUMB" not in arc.dependent_reading.grammemes
        ):
            return
    return reading, scope


def project_infinitive(prefix, reading, choose, regions):
    """Apply existing control grammar to the selected heads, preserving their groups."""
    from .composition import controlled

    (root,) = reading.roots
    forms = reading.morphology
    frame = FRAMES.get(forms[root].lemma)
    links = [a for a in reading.arcs if a.label == "xcomp"]
    if not frame or len(links) != 1 or links[0].head != root:
        return
    verb = links[0].dependent
    if forms[verb].pos != "INFN":
        return
    core = {root, verb}
    extra = []
    governed = []
    for arc in reading.arcs:
        if arc == links[0]:
            continue
        if arc.head not in {root, verb}:
            if arc.label not in MODIFIERS:
                return
            extra.append(arc)
        elif (
            arc.head == root
            and arc.label == "obl"
            and frame.control == "recipient"
            and forms[arc.dependent].case in frame.recipient_cases
            and not any(
                a.head == arc.dependent and a.label == "case" for a in reading.arcs
            )
        ):
            core.add(arc.dependent)
        elif arc.label in {"nsubj", "obj", "neg"}:
            core.add(arc.dependent)
            governed.append(arc)
        elif arc.label in {"obl", "advmod"}:
            extra.append(arc)
        else:
            return
    if not any(a.label == "nsubj" and a.head == root for a in governed):
        return
    result = controlled(prefix, sorted(core), choose, regions, selected=forms)
    if not result:
        return
    _, arcs, roots, tree = result
    # Modal heads become operators. Never silently move their modifiers or
    # redirect an object to another predicate after a structural answer.
    if any(a.head in {root, verb} and a.head not in roots for a in extra):
        return
    if any(
        a.label == "obj"
        and not any(b.head == a.head and b.dependent == a.dependent for b in arcs)
        for a in governed
    ):
        return
    combined = tuple(sorted((*arcs, *extra), key=lambda a: a.dependent))
    return Reading(forms, combined, roots, ()), Scope(
        tree.operator, tree.anchors, roots, tree=tree
    )


def short_projection(forest, decision, text, selector, *, prefix=None):
    if any(
        i.code == "COMPUTATION_LIMIT" or i.subcode == "NO_ALTERNATIVE"
        for i in decision.issues
    ):
        return decision, forest
    if not forest.count or decision.complete or decision.probes or decision.recovery:
        return decision, forest
    if any(
        r.kind != "converb"
        or any(forest.forms[k][1].pos == "GRND" for k in forest.supported_forms[r.head])
        for r in decision.regions
    ):
        return decision, forest
    if not all(
        forest.forms[key[2]][1].pos in {"ADJS", "ADJF", "PRTS", "VERB"}
        and not forest.forms[key[2]][1].correction
        for key in forest.tops
    ):
        return decision, forest
    if not projectable(forest):
        return decision, forest
    forest, probes = choose_dependencies(forest, decision.source, text, selector)
    if probes and probes[-1].effect in {"invalid", "uncertain", "rejected"}:
        last = probes[-1]
        reason = {
            "invalid": "PROBE_NO_ANSWER",
            "uncertain": "AMBIGUOUS",
            "rejected": "NO_ALTERNATIVE",
        }[last.effect]
        return replace(
            decision,
            probes=probes,
            issues=(
                issue(reason, (decision.source[0], *last.span), last, terminal=True),
            ),
        ), forest
    reading = unique_reading(forest)
    regions = []
    if reading and prefix is not None and any(a.label == "xcomp" for a in reading.arcs):
        from .frontier import grammar_choice

        pending, issues = list(probes), []
        select = grammar_choice(
            selector, decision.source, forest.tokens, text, pending, issues
        )
        result = project_infinitive(prefix, reading, select, regions)
        probes = tuple(pending)
        if issues:
            return replace(decision, probes=probes, issues=tuple(issues)), forest
    else:
        result = project_scope(reading) if reading else None
    if not result:
        if probes and reading:
            links = tuple((a.head, a.label, a.dependent) for a in reading.arcs)
            blocked = issue(
                "SCOPE_NOT_COVERED",
                decision.source,
                "joint_dependencies",
                links,
                terminal=True,
                defer=True,
            )
            return replace(decision, probes=probes, issues=(blocked,)), forest
        return replace(decision, probes=probes), forest
    reading, scope = result
    candidate = replace(
        decision,
        complete=True,
        readings=1,
        reading=reading,
        scope=scope,
        regions=tuple(regions),
        probes=probes,
        expectations=(),
        issues=(),
        exclusions=(),
    )
    return validate_slots(
        candidate, forest.tokens, text, selector, prefix=prefix
    ), forest
