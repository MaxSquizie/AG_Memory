"""Use the grammar's nominal layouts as units of external government."""

from dataclasses import dataclass, replace
from itertools import pairwise, product

from ah.russian_grammar.nominal_groups import _groups as nominal_groups
from ah.russian_grammar.numerals import expressions
from ah.russian_grammar.quantity_groups import _groups as quantity_groups
from ah.russian_grammar.rules import attribute_agrees, known_forms

from .compiler import Attachment, Reading, compile_prefix
from .costs import charge
from .grammar import JOINT
from .groups import Region
from .prefix_pairs import Arc, PrefixPairs
from .probe_templates import Axis, form_rows
from .scopes import Scope, restore_clause


@dataclass(frozen=True)
class Layout:
    head: int
    outer: object
    forms: tuple
    edges: tuple
    kind: str


def layouts(prefix, head, outer, variants, edges, kind):
    keys = tuple(variants)
    for values in product(*variants.values()):
        charge("structure")
        forms = dict(zip(keys, values, strict=True))
        if all(
            label != "amod"
            or h not in forms
            or kind == "quantity"
            or attribute_agrees(forms[d], forms[h])
            for h, label, d in edges
        ):
            yield Layout(head, outer, tuple(forms.items()), tuple(edges), kind)


def series_layouts(prefix):
    tokens, domains = prefix.tokens, prefix.domains
    joins = {
        i
        for i, ds in enumerate(domains)
        if any(f.pos == "CONJ" and f.lemma in JOINT and not f.correction for f in ds)
    }
    if not joins:
        return
    if any(
        f.pos == "NUMR" or "NUMB" in f.grammemes for domain in domains for f in domain
    ):
        yield from counted_series(prefix, sorted(joins))
    labels = {
        "coordinator": "cc",
        "punctuation": "punct",
        "attribute": "amod",
        "possessive": "amod",
        "nominal_conjunct": "conj",
    }
    for start in range(min(joins)):
        if not any(f.pos in {"ADJF", "NOUN", "NPRO"} for f in domains[start]):
            continue
        for g in nominal_groups(
            tokens,
            start,
            256,
            bare_cases=("nomn", "accs", "gent", "datv", "ablt", "loct"),
        ):
            charge("structure")
            links = dict(g.extra)
            if not joins <= links.keys() or not all(
                v.role in labels for v in links.values()
            ):
                continue
            if not any(v.role == "nominal_conjunct" for v in links.values()):
                continue
            if any(
                v.role == "coordinator" and j not in joins for j, v in links.items()
            ):
                continue
            for noun in domains[g.noun]:
                if (
                    noun.pos != "NOUN"
                    or noun.case != g.case
                    or noun.lemma != g.lemma
                    or noun.correction
                ):
                    continue
                variants = {g.noun: (noun,)}
                edges = []
                for j, v in links.items():
                    label = labels[v.role]
                    edges.append((v.head, label, j))
                    variants[j] = tuple(
                        f
                        for f in domains[j]
                        if not f.correction
                        and (
                            label == "punct"
                            or (
                                f.lemma == v.lemma
                                and (
                                    label == "cc"
                                    and f.pos == "CONJ"
                                    or label == "conj"
                                    and f.pos == "NOUN"
                                    and f.case == g.case
                                    or label == "amod"
                                    and f.pos == "ADJF"
                                )
                            )
                        )
                    )
                outer = (
                    replace(noun, number="plur", gender=None)
                    if g.case == "nomn"
                    else noun
                )
                yield from layouts(prefix, g.noun, outer, variants, edges, "series")


def counted_series(prefix, joins):
    # Join complete groups by their external cases, never by the cases
    # of the counted nouns. Each numeral retains its own governor.
    choices = [[] for _ in range(len(joins) + 1)]
    for item in count_layouts(prefix):
        members = sorted(dict(item.forms))
        for j, (lo, hi) in enumerate(zip([None, *joins], [*joins, None], strict=True)):
            if (lo is None or members[0] == lo + 1) and (
                hi is None or members[-1] == hi - 1
            ):
                choices[j].append(item)
    for row in product(*choices):
        charge("structure")
        first = row[0]
        if any(other.outer.case != first.outer.case for other in row[1:]):
            continue
        forms = dict(pair for item in row for pair in item.forms)
        edges = [e for item in row for e in item.edges]
        for j, other in zip(joins, row[1:], strict=True):
            forms[j] = next(
                f
                for f in prefix.domains[j]
                if f.pos == "CONJ" and f.lemma in JOINT and not f.correction
            )
            edges.extend(((first.head, "conj", other.head), (other.head, "cc", j)))
        outer = (
            replace(first.outer, number="plur", gender=None)
            if first.outer.case == "nomn"
            else first.outer
        )
        yield Layout(first.head, outer, tuple(forms.items()), tuple(edges), "series")


def count_layouts(prefix):
    tokens, domains = prefix.tokens, prefix.domains
    for start, ds in enumerate(domains[:-1]):
        if not any(f.pos == "NUMR" or "NUMB" in f.grammemes for f in ds):
            continue
        for expr in expressions(tokens, start):
            if expr.kind not in {"cardinal", "both", "collective", "sesqui"}:
                continue
            for g in quantity_groups(tokens, start, expr, 256):
                if any(
                    v.role not in {"numeral", "numeral_part", "attribute", "possessive"}
                    for _, v in g.links
                ):
                    continue
                charge("structure")
                for noun in domains[g.noun]:
                    if (
                        noun.correction
                        or noun.pos != "NOUN"
                        or noun.lemma != g.lemma
                        or any(
                            getattr(noun, k) != getattr(g.morphology, k)
                            for k in ("case", "number", "gender", "animacy")
                        )
                    ):
                        continue
                    variants = {g.noun: (noun,)}
                    edges = []
                    for j, v in g.links:
                        label = {
                            "numeral": "nummod",
                            "numeral_part": "compound",
                            "attribute": "amod",
                            "possessive": "amod",
                        }[v.role]
                        edges.append((v.head, label, j))
                        variants[j] = tuple(
                            f
                            for f in domains[j]
                            if not f.correction
                            and (
                                "NUMB" in f.grammemes
                                or (
                                    f.lemma == v.lemma
                                    and v.morphology
                                    and all(
                                        not getattr(v.morphology, k)
                                        or getattr(f, k) == getattr(v.morphology, k)
                                        for k in (
                                            "pos",
                                            "case",
                                            "gender",
                                            "number",
                                            "animacy",
                                        )
                                    )
                                )
                            )
                        )
                    agreement = {(noun.number, noun.gender)}
                    if g.case == "nomn":
                        agreement = {
                            pair
                            for lemma, tag in known_forms(tokens[g.noun].surface)
                            if lemma == noun.lemma
                            and tag.POS == "NOUN"
                            and tag.case == noun.case
                            and tag.number == noun.number
                            for pair in expr.agreement(g.case, tag)
                        }
                    for number, gender in sorted(agreement, key=str):
                        outer = replace(noun, case=g.case, number=number, gender=gender)
                        yield from layouts(
                            prefix, g.noun, outer, variants, edges, "quantity"
                        )


def collective_layouts(prefix):
    from ah.russian_grammar.collective_agreement import head_lemmas

    domains = prefix.domains
    heads = head_lemmas()
    if not any(
        f.pos == "NOUN" and f.lemma in heads and f.case == "nomn"
        for d in domains
        for f in d
    ):
        return
    for a in prefix.arcs:
        noun, members = a.head_reading, a.dependent_reading
        if not (
            a.label == "nmod"
            and a.head < a.dependent
            and noun.case == "nomn"
            and noun.number == "sing"
            and noun.lemma in heads
            and members.pos == "NOUN"
            and members.case == "gent"
            and members.number == "plur"
            and not noun.correction
            and not members.correction
        ):
            continue
        variants = {a.head: (noun,), a.dependent: (members,)}
        edges = [(a.head, "nmod", a.dependent)]
        for i in range(a.head + 1, a.dependent):
            variants[i] = tuple(
                f
                for f in domains[i]
                if f.pos in {"ADJF", "PRTF"}
                and not f.correction
                and attribute_agrees(f, members)
            )
            edges.append((a.dependent, "amod", i))
        yield from layouts(
            prefix,
            a.head,
            replace(noun, number="plur", gender=None),
            variants,
            edges,
            "collective",
        )


def centre_rows(local, indices, options):
    from .centres import structures

    # Nominal predicates impose no number agreement. Two external
    # numbers for exactly the same internal readings are one analysis.
    seen = set()
    for model, compiled, solution in structures(local):
        a = model.subject
        if indices[model.root] not in options and not (
            a and indices[a.dependent] in options
        ):
            continue
        if (
            a
            and a.rule == "nominal_predication"
            and indices[a.dependent] in options
            and not any(e.rule == "auxiliary" for e in model.fixed.values())
        ):
            variants = options[indices[a.dependent]][a.dependent_reading]
            key = (
                a.head,
                a.head_reading,
                a.dependent,
                frozenset(v.forms for v in variants),
            )
            if key in seen:
                continue
            seen.add(key)
        yield model, compiled, solution


def prepare_groups(prefix, candidates):
    # The internal readings never replace the original token domains.
    # Check every external layout with the ordinary sentence constraints first.
    domains = prefix.domains
    by_span = {}
    candidates_kind = None
    for layout in candidates:
        members = tuple(sorted(dict(layout.forms)))
        if members != tuple(range(members[0], members[-1] + 1)):
            continue
        candidates_kind = layout.kind
        by_span.setdefault((members, layout.head), {}).setdefault(
            layout.outer, []
        ).append(layout)
    if not by_span:
        return
    # Different counts can coexist. Only overlapping boundaries compete.
    variants = {}
    for m, h in by_span:
        variants.setdefault(m[0] if candidates_kind == "quantity" else None, []).append(
            (m, h)
        )
    viable = []
    for group in product(*variants.values()):
        charge("structure")
        if any(m[-1] >= n[0] for (m, _), (n, _) in pairwise(group)):
            continue
        hidden = {j for m, h in group for j in m if j != h}
        options = {h: by_span[m, h] for m, h in group}
        indices = tuple(i for i in range(len(domains)) if i not in hidden)
        # A stable span only needs pairs for the newly appended token.
        key = (group, tuple((i, tuple(d)) for i, d in options.items()))
        cached = prefix.group_prefixes.get(key)
        local = cached[1] if cached else PrefixPairs()
        tokens = prefix.tokens
        for i in indices[len(local.tokens) :]:
            local.append(tokens[i], tuple(options[i]) if i in options else domains[i])
        prefix.group_prefixes[key] = (len(domains), local)
        compiled = compile_prefix(local, closed=True)
        solved = compiled.solve()
        if solved.exists:
            proofs = ((None, compiled, solved),)
        else:
            proofs = tuple(centre_rows(local, indices, options))
        if candidates_kind == "collective":
            # The synthetic plural is licensed only at a subject position.
            proofs = tuple(
                row
                for row in proofs
                if all(
                    isinstance(c, Attachment) and c.arc.label in {"nsubj", "nsubj:pass"}
                    for h in options
                    for c in row[2].supports()["head", indices.index(h)]
                )
            )
        if proofs:
            viable.append((group, indices, local, proofs))
    if not viable:
        return
    if candidates_kind == "series":
        rows = [
            (m, h, by_span[m, h], indices, local, *proofs[0][1:])
            for ((m, h),), indices, local, proofs in viable
        ]
        viable = [
            v
            for row, v in zip(rows, viable, strict=True)
            if len(v[-1]) > 1 or not redundant(row, rows)
        ]
    if not viable:
        return
    return by_span, viable


def prepared(prefix, factory):
    if factory not in prefix.group_proofs:
        prefix.group_proofs[factory] = prepare_groups(prefix, factory(prefix))
    return prefix.group_proofs[factory]


def open_groups(prefix):
    from .prefix_pairs import finite

    if len(prefix.tokens) < 3 or not any(
        (f.number == "plur" and (finite(f) or f.pos in {"ADJS", "ADJF", "PRTS"}))
        or (f.pos == "NOUN" and f.case == "nomn")
        for d in prefix.domains
        for f in d
    ):
        return
    links = set()
    count = 0
    for factory in (series_layouts, count_layouts, collective_layouts):
        data = prepared(prefix, factory)
        if not data:
            continue
        spans, viable = data
        for group, indices, _, proofs in viable:
            for _, _, solution in proofs:
                support = solution.supports()
                found = False
                for members, h in group:
                    for c in support["head", indices.index(h)]:
                        if not isinstance(c, Attachment) or c.arc.label not in {
                            "nsubj",
                            "nsubj:pass",
                        }:
                            continue
                        for layout in spans[members, h][c.arc.dependent_reading]:
                            found = True
                            links.add(
                                replace(
                                    c.arc,
                                    head=indices[c.arc.head],
                                    dependent=h,
                                    dependent_reading=dict(layout.forms)[h],
                                )
                            )
                if found:
                    count += solution.count
    prefix.group_links = tuple(sorted(links, key=repr))
    return count


def project_groups(prefix, factory, narrow, choose, regions):
    from .centres import select_centre

    data = prepared(prefix, factory)
    if not data:
        return
    by_span, viable = data
    domains = prefix.domains
    for pos in range(len(viable[0][0])):
        alternatives = tuple(dict.fromkeys(v[0][pos] for v in viable))
        if len(alternatives) < 2:
            continue
        labels = tuple(
            f"Group [{prefix.tokens[m[0]].start},{prefix.tokens[m[-1]].end}), head {prefix.tokens[h].surface} [{prefix.tokens[h].start}]"
            for m, h in alternatives
        )
        selected = choose(
            min(m[0] for m, _ in alternatives),
            max(m[-1] for m, _ in alternatives),
            "group",
            Axis.GROUP,
            labels,
        )
        if selected is None:
            return
        viable = [v for v in viable if v[0][pos] == alternatives[selected]]
    ((group, indices, local, proofs),) = viable
    selected = select_centre(
        local, proofs, lambda ts, c, r: narrow(ts, c, r, indices=indices)
    )
    if not selected:
        return
    _, compiled, solved = selected
    solved = narrow(local.tokens, compiled, solved, indices=indices)
    if solved.count != 1:
        return
    external, arcs, root = restore_clause(compiled, solved, indices)
    markers = tuple(a.dependent for a in arcs if a.rule == "nominal_link")
    arcs = tuple(
        a
        for a in arcs
        if a.dependent not in markers or a.dependent_reading.pos == "PRCL"
    )
    internal = []
    for members, head in group:
        outer = external[head]
        choices = list(dict.fromkeys(by_span[members, head][outer]))
        choice = resolve_forms(choices, choose)
        if not choice:
            return
        distribution = 0
        if choice.kind == "series":
            distribution = choose(
                members[0],
                members[-1],
                "group",
                Axis.COLLECTIVE,
                ("One group in one event", "Separate assertions"),
            )
            if distribution is None:
                return
        external.update(choice.forms)
        internal.extend(
            Arc(h, d, label, external[h], external[d], choice.kind)
            for h, label, d in choice.edges
        )
        for noun, label, num in choice.edges:
            if label == "nummod":
                inside = tuple(range(num, noun + 1))
                regions.append(
                    Region(
                        "external_case",
                        inside,
                        noun,
                        evidence=(outer.case, external[noun].case),
                    )
                )
        if choice.kind == "series":
            regions.append(
                Region(
                    "distributed" if distribution else "series",
                    members,
                    head,
                    root,
                    ("NOUN",),
                )
            )
    mapped = [
        replace(
            a, head_reading=external[a.head], dependent_reading=external[a.dependent]
        )
        for a in arcs
    ]
    return Reading(
        tuple(external[j] for j in range(len(domains))),
        tuple(mapped + internal),
        (root,),
        (),
    ), Scope("ATOM", markers, (root,))


# Avoid a boundary question for the same adjective attached to the same
# head both inside the layout and by the external solver.
def redundant(row, viable):
    members, head, options, indices, _, _, solved = row
    for wider, h, other, *_ in viable:
        if h != head or wider[-1] != members[-1] or wider[0] >= members[0]:
            continue
        extra = wider[: len(wider) - len(members)]
        supports = solved.supports()
        if any(
            not all(
                isinstance(a, Attachment)
                and a.arc.label == "amod"
                and indices[a.arc.head] == head
                for a in supports["head", indices.index(j)]
            )
            for j in extra
        ):
            continue
        for outer in supports["morph", indices.index(head)]:
            if outer not in other:
                break
            if any(
                not any(
                    set(x.forms) <= set(y.forms)
                    and set(x.edges) <= set(y.edges)
                    and all(
                        (head, "amod", j) in y.edges and dict(y.forms)[j] == f
                        for j, f in zip(extra, values, strict=True)
                    )
                    for y in other[outer]
                )
                for x in options[outer]
                for values in product(
                    *(supports["morph", indices.index(j)] for j in extra)
                )
            ):
                break
        else:
            return True
    return False


def resolve_forms(choices, choose):
    members = sorted(dict(choices[0].forms))
    for j in members:
        variants = tuple(dict.fromkeys(dict(x.forms)[j] for x in choices))
        if len(variants) > 1:
            picked = choose(j, j, "morphology", Axis.MORPHOLOGY, form_rows(variants))
            if picked is None:
                return
            choices = [x for x in choices if dict(x.forms)[j] == variants[picked]]
    if len(choices) != 1:
        return
    return choices[0]


def detached_layouts(prefix, host, left, right):
    from .prefix_pairs import relations

    if host.pos not in {"NOUN", "NPRO"}:
        return
    domains = prefix.domains
    head = right - 1
    for f in domains[head]:
        if f.correction:
            continue
        variants = {head: (f,)}
        edges = []
        start = left + 1
        if f.pos == "NOUN" and host.case and f.case == host.case:
            prep = tuple(
                p
                for p in domains[start]
                if ("case", "preposition_government") in relations(f, p)
            )
            if prep and start < head:
                variants[start] = prep
                edges.append((head, "case", start))
                start += 1
            for j in range(start, head):
                variants[j] = tuple(
                    a
                    for a in domains[j]
                    if a.pos in {"ADJF", "PRTF"}
                    and not a.correction
                    and attribute_agrees(a, f)
                )
                edges.append((head, "amod", j))
            if not prep:
                yield from layouts(
                    prefix,
                    head,
                    f,
                    variants,
                    [*edges, (left - 1, "appos", head)],
                    "Apposition to the preceding noun",
                )
            yield from layouts(
                prefix,
                head,
                f,
                variants,
                [*edges, (left - 1, "clarification", head)],
                "Clarification of the preceding group",
            )
        elif f.pos in {"ADJF", "PRTF"} and attribute_agrees(f, host):
            for j in range(start, head):
                variants[j] = tuple(
                    a for a in domains[j] if a.pos == "ADVB" and not a.correction
                )
                edges.append((head, "advmod", j))
            yield from layouts(
                prefix,
                head,
                f,
                variants,
                [*edges, (left - 1, "amod", head)],
                "Detached attribute",
            )
