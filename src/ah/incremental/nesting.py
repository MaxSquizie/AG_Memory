from dataclasses import dataclass, replace

from .compiler import Reading, compile_prefix
from .centres import centres, structures, state
from ah.russian_grammar.prepositions import DASHES
from .grammar import (
    can_be_impersonal,
    ALTERNATIVE,
    CONTRAST,
    JOINT,
    LOGICAL,
    governors,
    universal,
)
from .groups import Region, delimit, project
from .prefix_pairs import Arc
from .probe_templates import Axis, Focus
from .scopes import Scope, marker


@dataclass(frozen=True, slots=True)
class Branch:
    operator: str
    anchors: tuple[int, ...]
    children: tuple["Branch", ...] = ()
    root: int | None = None


def nested(prefix, parse, choose, regions, *, verified=None, subtrees=None):
    tokens = prefix.tokens
    domains = prefix.domains
    candidates = (
        tuple(centres(prefix))
        if verified is None
        else tuple((leaf[2], leaf[2]) for leaf in verified.values())
    )

    def has_centre(lo, hi):
        return any(lo <= h < hi and lo <= s < hi for h, s in candidates)

    if len({h for h, _ in candidates}) < 2:
        return
    forms = {}
    leaves = []
    pending = []
    series = []
    binders = {}

    def conj(i, lemma):
        return marker(domains[i], lemma, "CONJ")

    def split(lo, hi):
        if lo >= hi or not has_centre(lo, hi):
            return
        if verified is not None and tuple(range(lo, hi)) in verified:
            ids = tuple(range(lo, hi))
            leaves.append(ids)
            return Branch("ATOM", ids, root=len(leaves) - 1)
        stack = []
        stops = []
        for i in range(lo, hi):
            delimit(stack, tokens[i].surface)
            if (
                not stack and tokens[i].surface in {",", ";", ":"}
                and (verified is None or not any(i in leaf for leaf in verified))
            ):
                stops.append(i)
        if stack:
            return
        from ah.russian_grammar.clauses import typed_boundaries

        for link, kind in typed_boundaries(tokens[lo:hi]):
            start, mid, stop = lo + link.start, lo + link.marker, lo + link.stop
            if mid == lo:
                if kind == "result" or not stops or tokens[stops[0]].surface != ",":
                    return
                cut = stops[0]
                main = cut + 1
                if kind == "condition" and main < hi and tokens[main].surface.casefold() == "то":
                    particle = next((v for v in domains[main] if v.pos in {"PRCL", "CONJ"}), None)
                    if not particle:
                        return
                    forms[main] = particle
                    main += 1
                principal, subordinate = (main, hi), (stop, cut)
                forms[cut] = domains[cut][0]
            elif not stops or (stops[0] == start and start < mid):
                if not has_centre(lo, start):
                    continue
                principal, subordinate = (lo, start), (stop, hi)
                if start < mid:
                    forms[start] = domains[start][0]
            else:
                continue
            anchors = tuple(range(mid, stop))
            for i in anchors:
                form = next((f for f in domains[i] if not f.correction and
                             f.pos in {"ADVB", "CONJ", "PRCL"}), None)
                if form is None:
                    return
                forms[i] = form
            operands = (principal, subordinate) if kind == "cause" else (subordinate, principal)
            operator = {"condition":"IMPLIES","temporal":"TEMPORAL","cause":"CAUSAL","result":"CAUSAL"}[kind]
            if kind == "temporal":
                operands = (principal,subordinate)
            branch = join(operator, mid, *operands[0], *operands[1])
            if not branch:
                return
            return Branch(operator, anchors, branch.children)
        if stops:
            mid = stops[0]
            right = mid + 1
            if right >= hi:
                return
            forms[mid] = domains[mid][0]
            if any(f.lemma == "который" and f.pos == "ADJF" for f in domains[right]):
                hosts = tuple(
                    i
                    for i in range(lo, mid)
                    if any(
                        n.pos == "NOUN"
                        and n.number == v.number
                        and (n.number == "plur" or n.gender == v.gender)
                        for n in domains[i]
                        for v in domains[right]
                        if v.lemma == "который"
                    )
                )
                regions.append(Region("relative", tuple(range(right, hi)), right, evidence=hosts))
                return
            if tokens[mid].surface == "," and has_centre(right, hi):
                polar = tuple(j for j in range(right, hi) if marker(domains[j], "ли", "PRCL"))
                wh = any(
                    not v.correction
                    and (
                        v.pos == "NPRO"
                        and v.lemma == "кто"
                        or "Ques" in v.grammemes
                        and not conj(right, "когда")
                        and not conj(right, "что")
                        or v.pos == "ADJF"
                        and v.lemma == "какой"
                    )
                    for v in domains[right]
                )
                if conj(right, "что") and not any(
                    a.label in {"nsubj", "nsubj:pass", "csubj"}
                    and right < a.dependent < hi
                    and right < a.head < hi
                    for a in (
                        (*prefix.arcs, *prefix.predications)
                        if verified is None
                        else (arc for _, edges, _ in verified.values() for arc in edges)
                    )
                ):
                    wh = True
                if polar or wh:
                    regions.append(
                        Region(
                            "indirect_question",
                            tuple(range(right, hi)),
                            polar[0] if polar else right,
                            evidence=("EXISTS" if polar else "FILL_ROLE", lo, mid),
                        )
                    )
                    return
            if conj(right, "что"):
                forms[right] = conj(right, "что")
                return join("CONTENT", right, lo, mid, right + 1, hi)
            if (
                tokens[mid].surface == ":"
                and tokens[right].surface in {"«", '"', "„", "“"}
                and tokens[hi - 1].surface in {"»", '"', "“", "”"}
            ):
                forms[right] = domains[right][0]
                forms[hi - 1] = domains[hi - 1][0]
                end = hi - 1
                if end > right + 1 and tokens[end - 1].surface == ".":
                    end -= 1
                    forms[end] = domains[end][0]
                return join("QUOTE", mid, lo, mid, right + 1, end)
            for family, operator in ((JOINT,"AND"),(ALTERNATIVE,"OR"),(CONTRAST,"CONTRAST")):
                matches = [f for f in domains[right] if f.pos=="CONJ" and not f.correction and f.lemma in family]
                if len(matches)==1:
                    forms[right] = matches[0]
                    return join(operator, right, lo, mid, right + 1, hi)
            if any(f.pos == "CONJ" for f in domains[right]):
                return
            return join("LINK", mid, lo, mid, right, hi)
        # Only independent predicates on both sides can license an
        # asyndetic relation. A nominal copula or a remnant is not enough.
        for mid in range(lo + 1, hi - 1):
            if tokens[mid].surface not in DASHES:
                continue
            if not all(
                any(start <= h < end and h == s for h, s in candidates)
                for start, end in ((lo, mid), (mid + 1, hi))
            ):
                continue
            forms[mid] = domains[mid][0]
            return join("ASYNDETIC", mid, lo, mid, mid + 1, hi)
        cuts = [
            i
            for i in range(lo + 1, hi - 1)
            if any(conj(i, m) for m in LOGICAL | CONTRAST)
            and has_centre(lo, i)
            and has_centre(i + 1, hi)
        ]
        if cuts:
            mid = next((i for i in cuts if not conj(i, "и")), cuts[0])
            forms[mid] = next(
                conj(mid, m) for m in sorted(LOGICAL | CONTRAST) if conj(mid, m)
            )
            op = (
                "CONTRAST"
                if forms[mid].lemma in CONTRAST
                else "AND"
                if forms[mid].lemma in JOINT
                else "OR"
            )
            if len(cuts) > 1 and any(conj(i, "и") for i in cuts) and op == "OR":
                op = "MIXED"
            return join(op, mid, lo, mid, mid + 1, hi)
        ids = tuple(range(lo, hi))
        omitted = set()
        quant = lo + int(bool(marker(domains[lo], "не", "PRCL")))
        if quant < hi and any(
            universal(v) and not v.correction for v in domains[quant]
        ):
            binders[len(leaves)] = (quant, lo)
            omitted.update(range(lo, quant + 1))
        for i in range(lo + 1, hi - 1):
            link = conj(i, "и")
            if not link or i - 1 in omitted:
                continue
            adverbs = [
                tuple(f for f in domains[j] if f.pos == "ADVB" and not f.correction) for j in (i - 1, i + 1)
            ]
            if adverbs[0] and len(adverbs[1]) == 1:
                series.append((i, link, adverbs[1][0]))
                omitted.update((i, i + 1))
        kept = tuple(i for i in ids if i not in omitted)
        if verified is not None:
            if kept not in verified:
                return
        else:
            local = project(prefix, kept)
            if not compile_prefix(local, closed=True).solve().exists and not next(
                structures(local), None
            ):
                return
        leaves.append(kept)
        return Branch("ATOM", ids, root=len(leaves) - 1)

    def join(op, mid, l, r, a, b):
        left = split(l, r)
        if not left:
            return
        right = split(a, b)
        if not right:
            return
        branch = Branch(op, (mid,), (left, right))
        pending.append(branch)
        return branch

    tree = split(0, len(tokens))
    if not tree or not pending:
        return
    roots = []
    arcs = []
    embedded = {}

    # A local impersonal hypothesis must not compete away a shared
    # subject or dependent in an unmarked coordination.
    def independent_leaves(node):
        if node.operator == "ATOM":
            return set()
        if node.operator in {"AND", "OR", "MIXED", "CONTRAST"}:
            return set().union(*(independent_leaves(child) for child in node.children))
        return {
            child.root for child in node.children if child.operator == "ATOM"
        } | set().union(*(independent_leaves(child) for child in node.children))

    independent = independent_leaves(tree)
    # Only neighbouring leaves joined by the same coordination can share
    # a subject. Do not cross a subordinate or attribution boundary.
    predecessors = {}
    if verified is None and any(b.operator not in {"AND", "OR"} for b in pending):
        for branch in pending:
            if branch.operator != "AND":
                continue
            before, after = branch.children
            while before.operator == "AND":
                before = before.children[-1]
            while after.operator == "AND":
                after = after.children[0]
            if before.operator == after.operator == "ATOM":
                predecessors[after.root] = before.root
    for n, ids in enumerate(leaves):
        part = parse(ids)
        if not part:
            return
        assigned, edges, root = part
        if verified is None:
            # Animacy is a cue for metaphor or a fragment, never a veto.
            subject = next((a for a in edges if a.rule == "nominal_predication"), None)
            if (
                subject
                and subject.dependent_reading.animacy == "anim"
                and subject.head_reading.animacy == "inan"
                and not any(a.label == "cop" for a in edges)
            ):
                from .scopes import nominal_assertion

                if nominal_assertion(choose, ids[-1], left=ids[0]) != 0:
                    return
        if not any(a.label in {"nsubj", "nsubj:pass", "csubj"} for a in edges):
            verb = assigned[root]
            if (
                not state(verb, domains[root])
                and "Impe" not in verb.grammemes
                and not (n in independent and can_be_impersonal(verb))
                and verb.person not in {"1per", "2per"}
            ):
                if n not in predecessors or n in binders:
                    return
                source = roots[predecessors[n]]
                subjects = [
                    a.dependent for a in arcs if a.head == source and a.label == "nsubj"
                ]
                if len(subjects) != 1 or "Impe" in verb.grammemes:
                    return
                from .scopes import next_clause

                shared = next_clause(
                    prefix, ids, subjects[0], {**forms, **assigned}, None, choose, True
                )
                if not shared or shared[2] != root:
                    return
                _, links, _ = shared
                additions = [
                    a
                    for a in links
                    if a.label == "nsubj"
                    and a.head == root
                    and a.dependent == subjects[0]
                ]
                if len(additions) != 1 or set(links) != set(edges) | set(additions):
                    return
                if (
                    choose(
                        root,
                        root,
                        "shared",
                        Axis.SHARED_SUBJECT,
                        ("Shared subject", "Different or unknown subject"),
                    )
                    != 0
                ):
                    return
                edges = (*edges, replace(additions[0], rule="shared_subject"))
        if n in binders:
            from ah.russian_grammar.rules import attribute_agrees

            quant, begin = binders[n]
            target = quant + 1
            if (
                not any(a.label == "nsubj" and a.dependent == target for a in edges)
                or assigned[target].pos != "NOUN"
            ):
                return
            variants = [
                v
                for v in domains[quant]
                if universal(v)
                and v.pos == "ADJF"
                and not v.correction
                and attribute_agrees(v, assigned[target])
            ]
            if len(variants) != 1:
                return
            (forms[quant],) = variants
            if begin < quant:
                forms[begin] = marker(domains[begin], "не", "PRCL")
        if subtrees and ids in subtrees:
            embedded[n] = subtrees[ids]
        elif verified is not None and any(a.rule == "controlled_infinitive" for a in edges):
            from .composition import controlled

            result = controlled(prefix, ids, choose, regions, verified=edges)
            if not result:
                return
            selected, links, inner_roots, branch = result
            if selected != assigned:
                return
            if branch.operator in {"POSSIBLE","NECESSARY"}:
                # The modal verb is an operator. Only its subject moves
                # onto the infinitive; every other argument stays put.
                if {(a.dependent,a.label) for a in links} != {(a.dependent,a.label) for a in edges}:
                    return
                if any(a.head == root and a.label != "nsubj" for a in edges):
                    return
                edges = links
            elif set(links) != set(edges) or inner_roots[0] != root:
                return
            embedded[n] = (branch, inner_roots)
        forms.update(assigned)
        roots.append(root)
        arcs.extend(edges)
    for i, link, right in series:
        left = forms[i - 1]
        if left.pos != "ADVB" or not any(a.dependent == i - 1 and a.label == "advmod" for a in arcs):
            return
        forms[i], forms[i + 1] = link, right
        arcs.extend(
            (
                Arc(i - 1, i, "cc", left, link, "series"),
                Arc(i - 1, i + 1, "conj", left, right, "series"),
            )
        )
        regions.append(Region("series", (i - 1, i, i + 1), i - 1))
    if len(forms) != len(tokens):
        return

    def consequence_scope(node):
        # A leading condition may qualify any prefix of independent
        # conjuncts. Rotate only conjunctions whose two sides are complete.
        condition, body = node.children
        if condition.operator != "ATOM" or body.operator != "AND":
            return node
        parts = []
        joins = []

        def flatten(part):
            if part.operator == "AND":
                flatten(part.children[0])
                joins.append(part.anchors)
                flatten(part.children[1])
            else:
                parts.append(part)

        flatten(body)
        if condition.anchors[-1] >= parts[0].anchors[0]:
            return node
        embedded_roots = {roots[n] for n in embedded}
        subjects = {
            a.head: a for a in arcs if a.label in {"nsubj", "nsubj:pass", "csubj"}
        }
        limits = [len(parts)]
        for idx in reversed(range(len(parts))):
            part = parts[idx]
            if part.operator != "ATOM" or part.root in embedded_roots:
                return node
            subject = subjects.get(part.root)
            if not subject:
                return node
            # A continuation with a borrowed subject stays in its group.
            if idx and subject.dependent in part.anchors:
                limits.append(idx)
        if len(limits) == 1:
            return node

        def label(n):
            last = tokens[parts[n - 1].anchors[-1]]
            return f"Condition ends at «{last.surface}» [{last.start},{last.end})"

        options = tuple(label(n) for n in limits)
        choice = choose(
            node.anchors[0], parts[-1].anchors[-1], "scope", Axis.SCOPE, options
        )
        if choice is None:
            return
        n = limits[choice]
        if n == len(parts):
            return node
        result = parts[0]
        for j in range(1, n):
            result = Branch("AND", joins[j - 1], (result, parts[j]))
        result = Branch("IMPLIES", node.anchors, (condition, result))
        for j in range(n, len(parts)):
            result = Branch("AND", joins[j - 1], (result, parts[j]))
        return result

    def resolve(node):
        op = node.operator
        if op == "ATOM":
            if node.root in embedded:
                return embedded[node.root][0]
            body = Branch(op, node.anchors, root=roots[node.root])
            if node.root in binders:
                quant, begin = binders[node.root]
                body = Branch("FORALL", (quant,), (body,))
                if begin < quant:
                    body = Branch("NOT", (begin,), (body,))
            return body
        i = node.anchors[0]
        left = resolve(node.children[0])
        right = resolve(node.children[1])
        if not left or not right:
            return
        if op in {"LINK", "TEMPORAL", "MIXED", "ASYNDETIC"}:
            slot, options = {
                "ASYNDETIC": (
                    "clause",
                    ("AND", "BEFORE", "AFTER", "DURING", "IMPLIES"),
                ),
                "LINK": (
                    "clause",
                    ("AND", "BEFORE", "AFTER", "DURING"),
                ),
                "TEMPORAL": (
                    "temporal",
                    ("BEFORE", "AFTER", "DURING", "CONDITION"),
                ),
                "MIXED": (
                    "scope",
                    ("Conjunction inside disjunction", "Different scope"),
                ),
            }[op]
            def extent(part):
                if part.operator == "ATOM":
                    return part.anchors
                return tuple(j for child in part.children for j in extent(child))
            first, second = extent(left), extent(right)
            if not first or not second:
                return
            def quote(indices):
                return " ".join(tokens[j].surface for j in sorted(indices))

            question = Focus(
                {
                    "ASYNDETIC": Axis.CLAUSE,
                    "LINK": Axis.CLAUSE,
                    "TEMPORAL": Axis.TEMPORAL,
                    "MIXED": Axis.SCOPE,
                }[op],
                pair=(quote(first), quote(second)),
            )
            answer = choose(i, i, slot, question, options)
            if answer is None:
                return
            if op == "MIXED" and answer == 1:
                if left.operator == "AND" and right.operator == "ATOM":
                    inner = Branch("OR", (i,), (left.children[1], right))
                    return Branch("AND", left.anchors, (left.children[0], inner))
                if right.operator == "AND" and left.operator == "ATOM":
                    inner = Branch("OR", (i,), (left, right.children[0]))
                    return Branch("AND", right.anchors, (inner, right.children[1]))
                return
            op = "OR" if op == "MIXED" else options[answer]
        if op == "CONDITION":
            op = "IMPLIES"
            left, right = right, left
        regions.append(Region(op, node.anchors, i, evidence=(left.root, right.root)))
        if op not in {
            "AND",
            "OR",
            "IMPLIES",
            "CAUSAL",
            "CONTRAST",
            "BEFORE",
            "AFTER",
            "DURING",
            "CONTENT",
            "QUOTE",
        }:
            return
        if op in {"CONTENT", "QUOTE"}:
            if left.root is None or any(a.label == "obj" and a.head == left.root for a in arcs):
                return
            if forms[left.root].lemma not in governors(op) and (
                choose(
                    i,
                    i,
                    "source",
                    Axis.SOURCE,
                    ("Attributed content", "Other relation"),
                )
                != 0
            ):
                return
        if op == "CONTRAST":
            def principal(branch):
                while branch.root is None and branch.children:
                    branch = branch.children[0]
                return branch.root

            pair = principal(left), principal(right)
            if None in pair:
                return
            regions.append(Region("contrast", node.anchors, pair[0], evidence=pair))
            op = "AND"
        return Branch(op, node.anchors, (left, right))

    resolved = resolve(tree)
    # A dash or temporal connector may acquire a conditional reading
    # only after the relation probe. Use its final operator in every case.
    if resolved and resolved.operator == "IMPLIES":
        scoped = consequence_scope(resolved)
        if scoped and scoped is not resolved:
            evidence = {}

            def collect(branch):
                if branch.operator in {"AND", "IMPLIES"}:
                    evidence[branch.operator, branch.anchors] = tuple(
                        c.root for c in branch.children
                    )
                    for child in branch.children:
                        collect(child)

            collect(scoped)
            for j, region in enumerate(regions):
                key = region.kind, region.members
                if key in evidence:
                    regions[j] = replace(region, evidence=evidence[key])
        resolved = scoped
    if resolved:
        roots = [r for n, root in enumerate(roots) for r in embedded.get(n, (None, (root,)))[1]]
        return Reading(tuple(forms[i] for i in range(len(tokens))), tuple(arcs), tuple(roots), ()), Scope(
            resolved.operator, resolved.anchors, tuple(roots), tree=resolved
        )
