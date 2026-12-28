"""Intersect complete dependency derivations with an ordered remnant.

The automaton consumes one overt occurrence or epsilon per grammar position.
No relation names take part in this operation. Slots without structural
evidence remain conditional until a separate decision licenses the transfer.
"""

from dataclasses import dataclass, replace
from itertools import chain

from .compiler import Reading
from .costs import charge
from .groups import Region
from .scopes import Scope
from .syntax_selection import dependency_arc


@dataclass(frozen=True, slots=True)
class ScopedReading(Reading):
    scope: Scope
    regions: tuple[Region, ...]


def scoped(prefix):
    """Reuse the ordinary clause parser, never detach an embedded claim."""
    from .nesting import nested
    from .scopes import clause

    regions = []
    result = nested(prefix, lambda ids: clause(prefix, ids), lambda *_: None, regions)
    if result:
        r, scope = result
        # These regions contain only addresses of predicates and markers.
        if all(
            z.kind
            in {
                "CONTENT",
                "QUOTE",
                "AND",
                "OR",
                "contrast",
                "CONTRAST",
                "CAUSAL",
                "IMPLIES",
            }
            for z in regions
        ):
            return ScopedReading(
                r.morphology, r.arcs, r.roots, (), scope, tuple(regions)
            )


@dataclass(frozen=True, slots=True)
class Binding:
    # Source position, remnant occurrence (None for an epsilon transition).
    position: int
    occurrence: int | None


class Alignment:
    """Prefix DP. Column j depends only on column j-1 and its own left neighbour."""

    def __init__(self, size, missing):
        self.size = size
        self.missing = frozenset(missing)
        self.columns = []
        self.append_column(())

    def append_column(self, compatible):
        j = len(self.columns)
        column = {0: ()} if not j else {}
        for i in range(self.size):
            charge("structure")
            prev = []
            if i in self.missing and i in column:
                prev.append(j)
            if j and i in self.columns[-1] and i in compatible:
                prev.append(j - 1)
            if prev:
                column[i + 1] = tuple(prev)
        self.columns.append(column)

    def paths(self):
        stack = [(self.size, len(self.columns) - 1, ())]
        while stack:
            i, j, path = stack.pop()
            if not i and not j:
                yield path
                continue
            for k in self.columns[j].get(i, ()):
                stack.append((i - 1, k, (Binding(i - 1, None if j == k else k), *path)))


def derivations(forest, bounded):
    """Walk whole supported paths. Independent local links are never spliced."""
    # Keep identities of the grammar forms until all dependent heads are bound.
    seen = set()

    def rows():
        for top in sorted(forest.tops):
            stack = [((top,), (), ())]
            while stack:
                todo, leaves, arcs = stack.pop()
                if not todo:
                    key = tuple(sorted(leaves)), tuple(sorted(arcs))
                    yield forest.forms[top[2]][0], *key
                    continue
                node, *tail = todo
                if node[1] == node[0] + 1:
                    stack.append((tuple(tail), (*leaves, node[2]), arcs))
                    continue
                for head, dep, label in sorted(forest.paths[node], reverse=True):
                    charge("structure")
                    stack.append(
                        ((head, dep, *tail), leaves, (*arcs, (head[2], dep[2], label)))
                    )

    for root, leaves, arcs in bounded(rows()):
        key = root, leaves, arcs
        if key in seen:
            continue
        seen.add(key)
        forms = dict(forest.forms[k] for k in leaves)
        links = []
        for h, d, label in arcs:
            i, m = forest.forms[h]
            j, n = forest.forms[d]
            a = dependency_arc(i, j, label, m, n, root)
            if a is None:
                break
            links.append(a)
        else:
            yield Reading(
                tuple(forms[i] for i in range(len(forms))),
                tuple(sorted(links, key=lambda a: a.dependent)),
                (root,),
                (),
            )


def same_position(source, target):
    source = getattr(source, "infinitive", source)
    if target.correction:
        return False
    if source.pos != target.pos and not {source.pos, target.pos} <= {"NOUN", "NPRO"}:
        return False
    return not source.case or not target.case or source.case == target.case


def advance(prefix, old, source, rest):
    key = (old, source, rest[0].index)
    prior, chart = prefix.position_charts.get(key, ((), None))
    if chart is None or prior != rest[: len(prior)]:
        prior = ()
        chart = Alignment(len(old), range(len(old)))
    for w in rest[len(prior) :]:
        chart.append_column(
            {
                i
                for i, s in enumerate(source.morphology)
                if any(same_position(s, f) for f in w.domain)
            }
        )
    prefix.position_charts[key] = rest, chart
    return chart


def projected(prefix, old, source, remnant, bounded):
    from ah.russian_grammar.prepositions import DASHES

    from .gap_alignment import materialize
    from .positions import paradigm
    from .syntax import Forest

    # Transfer is proposed only at an actual ellipsis site. The dash
    # denotes a gap, not an independently asserted copula.
    gaps = [
        i - j
        for j, i in enumerate(k for k, w in enumerate(remnant) if w.surface in DASHES)
    ]
    if not remnant or len(set(gaps)) != len(gaps):
        return
    rest = tuple(w for w in remnant if w.surface not in DASHES)
    if not rest or len(rest) >= len(old):
        return
    chart = advance(prefix, old, source, rest)
    edges = {(a.head, a.dependent, a.label) for a in source.arcs}
    # Check exhaustion before allocating any expensive candidate forest.
    paths = tuple(bounded(chart.paths()))
    for path in paths:
        hidden = {b.position for b in path if b.occurrence is None}
        if not hidden:
            continue
        if len(gaps) > 1 or (
            gaps
            and len(old) == len(remnant)
            and any(
                f.pos in {"VERB", "PRTS", "ADJS"}
                for w in rest
                for f in w.domain
                if not f.correction
            )
        ):
            boundaries = {i - j for j, i in enumerate(sorted(hidden))}
            if not boundaries.issuperset(gaps):
                continue
        # Gaps that span both ends of the antecedent need independent
        # evidence for each omitted constituent. Keep the original order.
        words = []
        for b in path:
            i = b.position
            if i in hidden:
                words.append(replace(old[i], inherited=True, needs_confirmation=True))
            else:
                words.append(rest[b.occurrence])
        # Co-vary inherited heads with overt arguments. All agreement
        # variants share one chart and its existing grammar constraints.
        # Agreement can pass through several omitted positions. Only
        # positions joined to an overt anchor need their other forms.
        anchored = set(range(len(words))) - hidden
        while True:
            expanded = anchored.copy()
            for a in source.arcs:
                if a.label in {
                    "amod",
                    "nummod",
                    "nsubj",
                    "nsubj:pass",
                    "aux",
                    "aux:pass",
                    "cop",
                    "acl",
                }:
                    if a.dependent in anchored:
                        expanded.add(a.head)
                    if a.head in anchored and a.label not in {
                        "nsubj",
                        "nsubj:pass",
                        "nummod",
                    }:
                        expanded.add(a.dependent)
            if expanded == anchored:
                break
            anchored = expanded
        surfaces = []
        domains = []
        for i, (w, s) in enumerate(zip(words, source.morphology, strict=True)):
            if i in hidden:
                changing = i in anchored
                choices = (
                    dict(paradigm(w.surface, s))
                    if changing
                    else {getattr(s, "infinitive", s): w.surface}
                )
                choices = {f: t for f, t in choices.items() if same_position(s, f)}
            else:
                choices = {f: w.surface for f in w.domain if same_position(s, f)}
            surfaces.append(choices)
            domains.append(tuple(choices))
        if not all(domains):
            continue
        chart_key = tuple(words), tuple(domains), source.roots, tuple(sorted(edges))
        if chart_key not in prefix.position_forests:
            # Cache by layout, lexical domains and the full source relation set.
            prefix.position_forests[chart_key] = Forest(
                tuple(materialize(words)),
                lexical=tuple(domains),
                shape=(source.roots, edges),
            )
        forest = prefix.position_forests[chart_key]
        proposals = chain(
            ()
            if any(a.rule in {"counted_object", "counted_subject"} for a in source.arcs)
            else derivations(forest, bounded),
            provider_readings(forest.tokens, domains, source, bounded),
        )
        for r in merge_passive(proposals):
            if (
                r.roots != source.roots
                or {(a.head, a.dependent, a.label) for a in r.arcs} != edges
            ):
                continue
            row = tuple(
                replace(
                    w, domain=(f,), surface=surfaces[i][getattr(f, "infinitive", f)]
                )
                for i, (w, f) in enumerate(zip(words, r.morphology, strict=True))
            )
            yield row, r


def merge_passive(proposals):
    """Delegate role choice only for a complete set of syntactic witnesses.

    A single passive_agent proof cannot authorize a material or tool.
    Several dependents must also preserve correlations between readings.
    """
    alternatives = {"passive_agent", "passive_oblique"}
    groups = {}
    for r in proposals:
        labels = tuple(a.rule for a in r.arcs if a.rule in alternatives)
        if not labels:
            yield r
            continue
        key = replace(
            r,
            arcs=tuple(
                replace(a, rule="short_predication") if a.rule in alternatives else a
                for a in r.arcs
            ),
        )
        groups.setdefault(key, {})[labels] = r
    for key, proofs in groups.items():
        if len(proofs) == 2 ** len(next(iter(proofs))):
            yield key
        else:
            yield from proofs.values()


def provider_readings(tokens, domains, source, bounded):
    """Use original group providers; the source shape filters their choices."""
    from .compiler import compile_prefix
    from .composition import controlled
    from .groups import detached, discourse, insertion
    from .prefix_pairs import PrefixPairs
    from .scopes import clause, compose

    multi = source is None or len(source.roots) > 1
    if not multi and not any(
        a.label in {"nummod", "aux"}
        or a.rule in {"detached", "detached_member", "controlled_infinitive"}
        for a in source.arcs
    ):
        return
    local = PrefixPairs()
    for t, domain in zip(tokens, domains, strict=True):
        local.append(t, domain)
    if multi and any(
        t.surface in {",", ":", ";"} or any(f.pos == "CONJ" for f in d)
        for t, d in zip(tokens, domains, strict=True)
    ):
        projected_scope = scoped(local)
        if projected_scope is not None:
            yield projected_scope
        if isinstance(source, ScopedReading) and source.scope.tree is None:
            # Coordination with one subject shared by several predicates
            # has no internal split point accepted by nested().
            coordinated = compose(local)
            if coordinated and len(coordinated[0].roots) > 1:
                r, scope = coordinated
                yield ScopedReading(r.morphology, r.arcs, r.roots, (), scope, ())
    if source is not None and any(a.label in {"nummod", "aux"} for a in source.arcs):
        compiled = compile_prefix(local, closed=True)
        for assignment in bounded(compiled.solve().enumerate()):
            yield compiled.reading(assignment)
    if source is not None and not any(
        a.rule in {"detached", "detached_member", "controlled_infinitive"}
        for a in source.arcs
    ):
        return
    parsed = {}

    def part(indices):
        if indices not in parsed:
            parsed[indices] = clause(local, indices)
        return parsed[indices]

    # Enumerate structural decisions, never issue a semantic probe on a
    # partially validated candidate. A choice is usable only with the full
    # licensed shape and the subsequent explicit transfer decision.
    for provider in (controlled, detached, insertion, discourse):
        pending = [()]

        def branches(pending=pending):
            while pending:
                yield pending.pop()

        for path in bounded(branches()):
            index = 0

            def branch(lo, hi, slot, axis, options, path=path, pending=pending):
                nonlocal index
                if index == len(path):
                    pending.extend((*path, k) for k in range(len(options)))
                    return None
                index += 1
                return path[index - 1]

            if provider is controlled:
                result = controlled(local, tuple(range(len(tokens))), branch, [])
                if result:
                    forms, arcs, roots, _ = result
                    if len(roots) > 1 or (
                        source is not None
                        and len(source.roots) == 1
                        and any(a.rule == "controlled_infinitive" for a in source.arcs)
                    ):
                        yield Reading(
                            tuple(forms[i] for i in range(len(tokens))),
                            tuple(arcs),
                            roots,
                            (),
                        )
                continue
            result = (
                provider(local, part, branch, [])
                if provider is discourse
                else provider(local, part, branch)
            )
            if result:
                forms, arcs, root = result
                yield Reading(
                    tuple(forms[i] for i in range(len(tokens))), arcs, (root,), ()
                )
