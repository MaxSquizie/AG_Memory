"""Share optional grammatical positions across incremental remnant prefixes."""

from dataclasses import dataclass, replace

from ah.russian_grammar.parser import AnalysisBudgetExceeded
from ah.russian_grammar.prepositions import DASHES

from .analytic import Future
from .compiler import Reading, compile_prefix
from .costs import charge
from .ellipsis import Recovery, Transfer, transfer_choice
from .grammar import ADDITIVE, ALTERNATIVE
from .nesting import nested
from .position_lattice import ScopedReading
from .prefix_pairs import Occurrence, PrefixPairs, finite
from .probe_templates import Axis, form_rows
from .probes import describe


@dataclass(frozen=True)
class Word:
    surface: str
    index: int
    domain: tuple
    inherited: bool = False
    needs_confirmation: bool = False


def materialize(words):
    offset = 0
    for w in words:
        yield Occurrence(w.surface, offset, offset + len(w.surface))
        offset += len(w.surface) + 1


def solve(words):
    local = PrefixPairs()
    for t, w in zip(materialize(words), words, strict=True):
        if not w.domain:
            return
        local.append(t, w.domain)
    from .predication import short_predicate
    from .centres import complete_centre

    if any(w.surface in DASHES for w in words):
        nominal = complete_centre(local)
        if nominal and nominal.morphology[nominal.roots[0]].pos == "NOUN":
            yield nominal
    short = short_predicate(local, lambda ts, c, r: r)
    if short:
        yield short[0]
    compiled = compile_prefix(local, closed=True)
    for assignment in bounded(compiled.solve().enumerate()):
        reading = compiled.reading(assignment)
        if any(f.correction for f in reading.morphology):
            continue
        if len(reading.roots) != 1:
            continue
        predicate = reading.morphology[reading.roots[0]]
        if (
            any(a.label in {"nsubj", "nsubj:pass"} for a in reading.arcs)
            or "Impe" in predicate.grammemes
            or predicate.person in {"1per", "2per"}
        ):
            yield reading


def bounded(rows):
    # Never select from a partial product, even if it contained one answer.
    for count, row in enumerate(rows, 1):
        charge("structure")
        if count > MAX_ALTERNATIVES:
            raise AnalysisBudgetExceeded("parallel readings")
        yield row


MAX_ALTERNATIVES = 1024


def extend(prefix, old, reading, remnant):
    from .positions import Positions

    if not remnant or sum(w.surface in DASHES for w in remnant) > 1:
        return
    rebind = any(
        finite(f) or f.pos == "NUMR" or "NUMB" in f.grammemes
        for w in remnant
        for f in w.domain
    )
    key = (old, reading, remnant[0].index, rebind)
    prior, network = prefix.position_networks.get(key, ((), None))
    if network is None or remnant[: len(prior)] != prior:
        prior, network = (), Positions(old, reading, rebind=rebind)
    for w in remnant[len(prior) :]:
        network.append(w)
    prefix.position_networks[key] = remnant, network
    return network


def complete(prefix, old, reading, remnant, *, conditional=False):
    if conditional:
        from .position_lattice import projected

        yield from projected(prefix, old, reading, remnant, bounded)
        return
    if len(reading.roots) != 1:
        return
    network = extend(prefix, old, reading, remnant)
    if network is not None:
        yield from network.results(bounded)


def supported_groups(prefix, words, groups, sources, *, conditional=False):
    # A star join: retain the source only when every remnant has support.
    # Independent clause alternatives never form a Cartesian product.
    for base in sources:
        branches = []
        for sep, begin, end in groups:
            rows = tuple(
                dict.fromkeys(
                    (row, r, words[sep:begin])
                    for row, r in bounded(
                        complete(
                            prefix,
                            base[1],
                            base[2],
                            words[begin:end],
                            conditional=False,
                        )
                    )
                )
            )
            if not rows and conditional:
                rows = tuple(
                    dict.fromkeys(
                        (row, r, words[sep:begin])
                        for row, r in bounded(
                            complete(
                                prefix,
                                base[1],
                                base[2],
                                words[begin:end],
                                conditional=True,
                            )
                        )
                    )
                )
            if not rows:
                break
            branches.append(rows)
        else:
            yield base, branches


def shift_branch(tree, offset):
    return replace(
        tree,
        anchors=tuple(i + offset for i in tree.anchors),
        children=tuple(shift_branch(c, offset) for c in tree.children),
        root=None if tree.root is None else tree.root + offset,
    )


def assemble(parts, subtrees, regions):
    words = []
    forms = []
    arcs = []
    roots = []
    leaves = {}
    for markers, row, reading in parts:
        words.extend(markers)
        forms.extend(
            next(
                (f for f in w.domain if f.pos == "CONJ" and not f.correction),
                w.domain[0],
            )
            for w in markers
        )
        offset = len(words)
        words.extend(row)

        def shifted(f, offset=offset):
            return (
                replace(f, auxiliary=f.auxiliary + offset)
                if isinstance(f, Future)
                else f
            )

        forms.extend(shifted(f) for f in reading.morphology)
        edges = tuple(
            replace(
                a,
                head=a.head + offset,
                dependent=a.dependent + offset,
                head_reading=shifted(a.head_reading),
                dependent_reading=shifted(a.dependent_reading),
            )
            for a in reading.arcs
        )
        arcs.extend(edges)
        roots.append(offset + reading.roots[0])
        ids = tuple(range(offset, len(words)))
        if isinstance(reading, ScopedReading):
            if reading.scope.tree is None:
                raise ValueError("MISSING_SCOPE_TREE")
            subtrees[ids] = (
                shift_branch(reading.scope.tree, offset),
                tuple(offset + i for i in reading.roots),
            )
            for z in reading.regions:
                regions.append(
                    replace(
                        z,
                        members=tuple(i + offset for i in z.members),
                        head=z.head + offset,
                        parent=z.parent + offset if z.parent is not None else None,
                        evidence=tuple(
                            None if i is None else i + offset for i in z.evidence
                        ),
                    )
                )
        leaves[ids] = (
            {j: forms[j] for j in ids},
            edges,
            roots[-1],
        )
    return tuple(words), Reading(tuple(forms), tuple(arcs), tuple(roots), ()), leaves


def select_alignment(prefix, rows, choose):
    # Contrast original occurrences, even when inserted words shift indices.
    for i in range(len(prefix.tokens)):
        if len(rows) < 2:
            break
        groups = {}
        for row in rows:
            words, reading, _ = row
            j = next(
                (j for j, w in enumerate(words) if w.index == i and not w.inherited),
                None,
            )
            if j is None:
                break
            groups.setdefault(reading.morphology[j], []).append(row)
        else:
            if len(groups) > 1:
                forms = prefix.domains[i]
                groups = dict(
                    sorted(
                        groups.items(),
                        key=lambda pair: (
                            forms.index(pair[0]) if pair[0] in forms else len(forms)
                        ),
                    )
                )
                ans = choose(
                    i, i, "morphology", Axis.MORPHOLOGY, form_rows(tuple(groups))
                )
                if ans is None:
                    return
                rows = list(groups.values())[ans]
    for i in range(len(prefix.tokens)):
        if len(rows) < 2:
            break
        groups = {}
        for row in rows:
            words, reading, _ = row
            arc = next(
                (
                    a
                    for a in reading.arcs
                    if words[a.dependent].index == i
                    and not words[a.dependent].inherited
                ),
                None,
            )
            if not arc:
                break
            groups.setdefault(words[arc.head].index, []).append(row)
        else:
            if len(groups) > 1:
                ans = choose(
                    i,
                    i,
                    "attachment",
                    Axis.ATTACHMENT,
                    tuple(describe(prefix.tokens, j) for j in groups),
                )
                if ans is None:
                    return
                rows = list(groups.values())[ans]
    for i in range(len(prefix.tokens)):
        if len(rows) < 2:
            break
        groups = {}
        for row in rows:
            words, r, _ = row
            labels = [
                a.label
                for a in r.arcs
                if words[a.dependent].index == i and not words[a.dependent].inherited
            ]
            if len(labels) != 1:
                break
            groups.setdefault(labels[0], []).append(row)
        else:
            if len(groups) > 1:
                ans = choose(
                    i,
                    i,
                    "structure",
                    Axis.STRUCTURE,
                    tuple({"dependency": label} for label in groups),
                )
                if ans is None:
                    return
                rows = list(groups.values())[ans]
    for i in sorted({w.index for words, _, _ in rows for w in words if w.inherited}):
        if len(rows) < 2:
            break
        groups = {}
        for row in rows:
            words, r, _ = row
            j = next(
                (j for j, w in enumerate(words) if w.inherited and w.index == i), None
            )
            label = (
                None
                if j is None
                else next((a.label for a in r.arcs if a.dependent == j), "root")
            )
            groups.setdefault(label, []).append(row)
        if len(groups) > 1:
            ans = transfer_choice(choose, i, i, describe(prefix.tokens, i), groups)
            if ans is None:
                return
            rows = list(groups.values())[ans]
            # This exact position has already been confirmed.
            rows = [
                (
                    tuple(
                        replace(w, needs_confirmation=False)
                        if w.inherited and w.index == i
                        else w
                        for w in words
                    ),
                    r,
                    markers,
                )
                for words, r, markers in rows
            ]
    if len(rows) == 1:
        return rows[0]
    return False


def scope_sources(candidates):
    """Collapse the bare infinitive edge only when the same attachments
    have a complete control analysis. Keep other object assignments."""
    governed = {
        (
            r.morphology,
            r.roots,
            frozenset((a.head, a.dependent, a.label) for a in r.arcs),
        )
        for _, _, r in candidates
        if len(r.roots) == 2
    }
    for candidate in candidates:
        r = candidate[2]
        links = [a for a in r.arcs if a.label == "xcomp"]
        if len(links) == 1:
            edge = links[0]
            key = (
                r.morphology,
                (edge.head, edge.dependent),
                frozenset((a.head, a.dependent, a.label) for a in r.arcs if a != edge),
            )
            if key in governed:
                continue
        yield candidate


def definite_predicate(words):
    for w in words:
        forms = [f for f in w.domain if not f.correction]
        if forms and all(finite(f) or f.pos in {"ADJS", "PRTS"} for f in forms):
            return True
    return False


def unmarked_gap(remnant):
    return not definite_predicate(remnant) and any(
        f.case == "nomn" and f.pos in {"NOUN", "NPRO"} and not f.correction
        for w in remnant
        for f in w.domain
    )


def forest_sources(tokens):
    from .position_lattice import derivations
    from .syntax import Forest

    yield from derivations(Forest(tokens), bounded)


def ordered_branches(prefix, words, cuts):
    """Match overt parallel predicates before proposing new silent heads."""
    from .position_lattice import provider_readings

    for sep, begin in cuts:
        rest = words[begin:]
        if not sep or len(rest) > sep or not any(w.surface in DASHES for w in rest):
            continue
        if not any(
            finite(f) or f.pos in {"PRTS", "ADJS"}
            for w in rest
            for f in w.domain
            if not f.correction
        ):
            continue
        old = words[:sep]
        local_tokens = tuple(materialize(old))

        for candidates in (
            bounded(
                provider_readings(local_tokens, [w.domain for w in old], None, bounded)
            ),
            solve(old),
            forest_sources(local_tokens),
        ):
            branches = {}
            for base in scope_sources([((), old, r) for r in candidates]):
                rows = tuple(
                    dict.fromkeys(
                        (row, r, words[sep:begin])
                        for row, r in bounded(
                            complete(prefix, old, base[2], rest, conditional=True)
                        )
                        if any(not row[i].inherited for i in r.roots)
                    )
                )
                if rows:
                    branches[base] = [rows]
            if branches:
                return [(0, 0, sep), (sep, begin, len(words))], branches


def project(prefix, source, choose=None, report=None, *, ordinary=False):
    tokens = prefix.tokens
    words = tuple(
        Word(t.surface, i, d)
        for i, (t, d) in enumerate(zip(tokens, prefix.domains, strict=True))
    )
    marked = any(w.surface in DASHES for w in words)
    if not marked and not any(
        w.surface == ","
        or any(f.pos == "CONJ" and f.lemma in ADDITIVE | ALTERNATIVE for f in w.domain)
        for w in words
    ):
        return
    # Isolate all clausal boundaries before solving the first parallel pair.
    cuts = []
    for i, w in enumerate(words):
        if not i:
            continue
        if w.surface == ",":
            cuts.append((i, i + 1))
        elif any(
            f.pos == "CONJ" and f.lemma in ADDITIVE | ALTERNATIVE | {"что"}
            for f in w.domain
        ):
            if cuts and cuts[-1][1] == i:
                cuts[-1] = (i - 1, i + 1)
            elif (marked and any(z.surface in DASHES for z in words[i + 1 :])) or (
                not marked
                and len(words) - i >= 3
                and unmarked_gap(words[i + 1 :])
                and any(
                    any(not f.correction for f in w.domain)
                    and all(
                        f.case == "nomn" and f.pos in {"NOUN", "NPRO"}
                        for f in w.domain
                        if not f.correction
                    )
                    for w in words[i + 1 :]
                )
                and not any(f.pos == "INFN" for w in words[i + 1 :] for f in w.domain)
            ):
                cuts.append((i, i + 1))
    if not cuts:
        return
    bounds = [(0, 0), *cuts]
    groups = [
        (sep, begin, stop)
        for (sep, begin), stop in zip(
            bounds, [*(s for s, _ in cuts), len(words)], strict=True
        )
    ]
    first = next(
        (
            i
            for i, (_, lo, hi) in enumerate(groups)
            if any(w.surface in DASHES for w in words[lo:hi])
        ),
        0,
    )
    if (
        not first
        and marked
        and len(groups) > 1
        and any(w.surface in DASHES for w in words[groups[1][1] :])
    ):
        first = 1
    if not marked:
        # A coordinator can introduce a series of parallel remnants.
        # A complementizer on its own does not license this operation.
        first = next(
            (
                i
                for i, (sep, lo, hi) in enumerate(groups)
                if i
                and any(
                    f.pos == "CONJ" and f.lemma in ADDITIVE | ALTERNATIVE
                    for w in words[sep:lo]
                    for f in w.domain
                )
            ),
            0,
        )
        if first:
            # With an overt predicate, reopen only if an ordinary clause
            # still leaves an orphan. Delay this check until the boundary.
            for _, begin, end in groups[first:]:
                rest = words[begin:end]
                if definite_predicate(rest) and (
                    choose is None or next(solve(rest), None) is not None
                ):
                    return
    if not first:
        return
    if len(groups) == first + 1:
        from .centres import explicit_nominal
        from .groups import project as local_prefix

        _, lo, hi = groups[first]
        if explicit_nominal(local_prefix(prefix, range(lo, hi))):
            return
    explicit = []
    for sep, lo, hi in groups[:first]:
        row = words[lo:hi]
        if not row:
            return
        if row not in prefix.position_sources:
            prefix.position_sources[row] = tuple(solve(row))
        explicit.append([(words[sep:lo], row, r) for r in prefix.position_sources[row]])
    if choose is None:
        # Never ask the model or accept a proof on an open fragment.
        _, lo, hi = groups[-1]
        if hi <= lo:
            return
        possible = False
        from .position_lattice import advance

        rest = tuple(w for w in words[lo:hi] if w.surface not in DASHES)
        for _, old, r in explicit[-1]:
            if rest and len(rest) < len(old):
                advance(prefix, old, r, rest)
            network = extend(prefix, old, r, words[lo:hi])
            if network and len(network.words) > len(old):
                _, solution = network.propagate()
                possible |= solution.exists
        return possible
    branches = {}
    ordered = ordered_branches(prefix, words, cuts) if marked else None
    if ordered:
        groups, branches = ordered
        first = 1
        explicit = [list(branches)]
    if not branches and all(explicit[:-1]):
        branches = dict(supported_groups(prefix, words, groups[first:], explicit[-1]))
    if not branches and (
        marked
        or (
            not ordinary
            and all(unmarked_gap(words[lo:hi]) for _, lo, hi in groups[first:])
        )
    ):
        from .position_lattice import derivations, provider_readings
        from .syntax import Forest

        sep, lo, hi = groups[first - 1]
        old = words[lo:hi]
        candidates = list(explicit[-1])
        if not all(explicit[:-1]):
            candidates = []
        elif not candidates:
            tokens_old = tuple(materialize(old))
            providers = provider_readings(
                tokens_old, [w.domain for w in old], None, bounded
            )
            candidates.extend((words[sep:lo], old, r) for r in bounded(providers))
            forest = Forest(tokens_old)
            candidates.extend(
                (words[sep:lo], old, r) for r in derivations(forest, bounded)
            )
        branches = dict(
            supported_groups(
                prefix,
                words,
                groups[first:],
                scope_sources(candidates),
                conditional=True,
            )
        )
        # A comma may belong to a group inside a clause. Accept a wider
        # boundary only if both complete trees are licensed by the grammar.
        if not branches and len(groups) > 2:
            for sep, begin in reversed(cuts[:first]):
                if (
                    not sep
                    or begin >= len(words)
                    or not any(w.surface in DASHES for w in words[begin:])
                ):
                    continue
                old = words[:sep]
                tokens_old = tuple(materialize(old))
                domains = [w.domain for w in old]
                providers = provider_readings(tokens_old, domains, None, bounded)
                candidates = [((), old, r) for r in bounded(providers)]
                candidates.extend(
                    ((), old, r) for r in derivations(Forest(tokens_old), bounded)
                )
                pair = [(sep, begin, len(words))]
                branches = dict(
                    supported_groups(
                        prefix, words, pair, scope_sources(candidates), conditional=True
                    )
                )
                if branches:
                    groups = [(0, 0, sep), *pair]
                    explicit = [candidates]
                    first = 1
                    break
    if not branches:
        return

    def pick(rows):
        selected = select_alignment(prefix, rows, choose)
        if selected is False:
            report("AMBIGUOUS", "parallel alignment")
        if selected:
            row, reading, markers = selected
            return markers, row, reading

    parts = []
    for candidates in [*explicit[:-1], branches]:
        part = pick([(row, reading, markers) for markers, row, reading in candidates])
        if not part:
            return
        parts.append(part)
    for alternatives in branches[parts[-1]]:
        part = pick(alternatives)
        if not part:
            return
        parts.append(part)
    transfers = []
    offset = 0
    for markers, clause, _ in parts:
        offset += len(markers)
        anchors = [w.index for w in clause if not w.inherited]
        if not anchors:
            return
        transfers.extend(
            Transfer(offset + j, min(anchors), max(anchors))
            for j, w in enumerate(clause)
            if w.needs_confirmation
        )
        offset += len(clause)
    regions = []
    subtrees = {}
    row, r, leaves = assemble(parts, subtrees, regions)
    positions = tuple(materialize(row))
    local = PrefixPairs()
    for t, f in zip(positions, r.morphology, strict=True):
        local.append(t, (f,), evaluate=False)

    def remap(l, h, *args):
        indices = [w.index for w in row[l : h + 1] if not w.inherited] or [row[l].index]
        return choose(min(indices), max(indices), *args)

    resolved = nested(
        local,
        lambda ids: leaves.get(tuple(ids)),
        remap,
        regions,
        verified=leaves,
        subtrees=subtrees,
    )
    if not resolved:
        report("SCOPE_NOT_COVERED", "parallel scope", defer=True)
        return
    r, scope = resolved
    _, begin, end = groups[first - 1]
    origins = tuple(
        (source[0], tokens[w.index].start, tokens[w.index].end) for w in row
    )
    return Recovery(
        (source[0], tokens[begin].start, tokens[end - 1].end),
        origins,
        positions,
        r,
        scope,
        tuple(j for j, w in enumerate(row) if w.inherited),
        tuple(regions),
        conditional=tuple(transfers),
    )


def continuations(step, prefix, source, start):
    prior = step.decision
    old = tuple(
        Word(t.surface, j, (f,))
        for j, (t, f) in enumerate(
            zip(step.tokens, prior.reading.morphology, strict=True)
        )
    )
    tokens = (*step.tokens, *prefix.tokens)
    rest = tuple(
        Word(t.surface, len(old) + i, prefix.domains[i])
        for i, t in enumerate(prefix.tokens)
        if i >= start
    )
    compound = prior.scope and prior.scope.operator != "ATOM"
    results = (
        () if compound else tuple(bounded(complete(prefix, old, prior.reading, rest)))
    )
    if not results and (
        any(w.surface in DASHES for w in rest) or (start and unmarked_gap(rest))
    ):
        template = prior.reading
        if compound:
            template = ScopedReading(
                template.morphology,
                template.arcs,
                template.roots,
                (),
                prior.scope,
                prior.regions,
            )
        results = bounded(complete(prefix, old, template, rest, conditional=True))
    for row, result in results:
        origins = tuple(
            (
                prior.source[0] if w.inherited else source[0],
                tokens[w.index].start,
                tokens[w.index].end,
            )
            for w in row
        )
        scope, regions = None, []
        if isinstance(result, ScopedReading):
            if result.scope != prior.scope:
                continue
            scope, regions = result.scope, result.regions
        elif compound and any(a.rule == "controlled_infinitive" for a in result.arcs):
            # Decide the new attitude and controller after the user has
            # selected a source and licensed its transfers.
            scope = prior.scope
        elif compound:
            continue
        yield Recovery(
            prior.source,
            origins,
            tuple(materialize(row)),
            result,
            scope,
            tuple(j for j, w in enumerate(row) if w.inherited),
            regions=tuple(regions),
            previous_clause=True,
            conditional=tuple(
                Transfer(j, 0, len(prefix.tokens) - 1)
                for j, w in enumerate(row)
                if w.needs_confirmation
            ),
        )
