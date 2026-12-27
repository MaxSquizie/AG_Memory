"""Project parallel argument paths, then solve each expanded clause normally."""

from dataclasses import dataclass, replace
from itertools import product

from ah.russian_grammar.ellipsis import _noun_paradigm
from ah.russian_grammar.parser import AnalysisBudgetExceeded
from ah.russian_grammar.prepositions import DASHES
from ah.russian_grammar.rules import attribute_agrees

from .compiler import Reading, compile_prefix
from .costs import charge
from .ellipsis import Recovery
from .grammar import ADDITIVE, ALTERNATIVE
from .morphology import original_readings
from .nesting import nested
from .parallel import agreement_word
from .prefix_pairs import Occurrence, PrefixPairs, finite
from .probe_templates import Axis, form_rows
from .probes import describe


@dataclass(frozen=True)
class Word:
    surface: str
    index: int
    domain: tuple
    inherited: bool = False


def materialize(words):
    offset = 0
    for w in words:
        yield Occurrence(w.surface, offset, offset + len(w.surface))
        offset += len(w.surface) + 1


def inherited(surface, word, form):
    domain = tuple(
        f
        for f in original_readings(Occurrence(surface, 0, len(surface)))
        if f.lemma == form.lemma
        and f.pos == form.pos
        and f.tense == form.tense
        and f.transitivity == form.transitivity
        and f.case == form.case
    )
    return Word(surface, word.index, domain, True)


def solve(words):
    local = PrefixPairs()
    for t, w in zip(materialize(words), words, strict=True):
        if not w.domain:
            return
        local.append(t, w.domain)
    compiled = compile_prefix(local, closed=True)
    for assignment in bounded(compiled.solve().enumerate()):
        reading = compiled.reading(assignment)
        if any(f.correction for f in reading.morphology):
            continue
        if any(a.label == "neg" for a in reading.arcs):
            continue
        if any(a.label == "nsubj" for a in reading.arcs):
            yield reading


def signature(reading, index):
    arc = next(a for a in reading.arcs if a.dependent == index)
    case = arc.dependent_reading.case
    prep = next(
        (
            a.dependent_reading.lemma
            for a in reading.arcs
            if a.head == index and a.label == "case"
        ),
        None,
    )
    return arc.label, case, prep


def frame(reading):
    return sorted(
        (
            signature(reading, a.dependent)
            for a in reading.arcs
            if a.head in reading.roots
        ),
        key=str,
    )


def paths(reading, head):
    for arc in reading.arcs:
        if arc.head != head or arc.dependent_reading.pos != "NOUN":
            continue
        yield (arc.dependent,)
        for tail in paths(reading, arc.dependent):
            yield (arc.dependent, *tail)


def replacements(words, old, reading, start, end):
    # Each suffix of a path can be missing. An overt parent is checked
    # against the resolved dependency tree, just like an inherited parent.
    prep = start > 0 and any(f.pos == "PREP" for f in words[start - 1].domain)
    for path in paths(reading, reading.roots[0]):
        leaf = path[-1]
        form = reading.morphology[leaf]
        if bool(signature(reading, leaf)[2]) != prep:
            continue
        for variant in _noun_paradigm(old[leaf].surface, form.lemma):
            charge("structure")
            if variant.tag.case != form.case:
                continue
            noun = inherited(variant.word, old[leaf], form)
            if not any(
                all(
                    any(f.pos == "ADJF" and attribute_agrees(f, n) for f in w.domain)
                    for w in words[start:end]
                )
                for n in noun.domain
            ):
                continue
            ancestors = ()
            yield ancestors, noun, path
            for j in reversed(path[:-1]):
                markers = tuple(
                    replace(
                        old[a.dependent], domain=(a.dependent_reading,), inherited=True
                    )
                    for a in reading.arcs
                    if a.head == j and a.label == "case"
                )
                ancestors = (
                    *markers,
                    replace(old[j], domain=(reading.morphology[j],), inherited=True),
                    *ancestors,
                )
                yield ancestors, noun, path


def expansions(words, old, reading, begin=0, bindings=()):
    yield words, bindings
    for start in range(begin, len(words)):
        if not any(f.pos == "ADJF" for f in words[start].domain):
            continue
        pos = start - int(
            start > 0 and any(f.pos == "PREP" for f in words[start - 1].domain)
        )
        for end in range(start + 1, len(words) + 1):
            if not any(f.pos == "ADJF" for f in words[end - 1].domain):
                break
            for ancestors, noun, path in replacements(words, old, reading, start, end):
                if any(path == prior for prior, _, _ in bindings):
                    continue
                target = end + len(ancestors)
                row = (*words[:pos], *ancestors, *words[pos:end], noun, *words[end:])
                binding = (path, target, range(start + len(ancestors), target))
                yield from expansions(
                    row, old, reading, target + 1, (*bindings, binding)
                )


def matches(old, reading, bindings):
    if frame(old) != frame(reading):
        return False
    parents = {a.dependent: a for a in reading.arcs}
    for path, target, attributes in bindings:
        # Canonical insertion after the final modifier of this noun.
        # Other placements yield the same arcs but different token offsets.
        if any(
            a.head == target and a.label == "amod" and a.dependent > target
            for a in reading.arcs
        ):
            return False
        if not all(
            j in parents and parents[j].label == "amod" and parents[j].head == target
            for j in attributes
        ):
            return False
        for source in reversed(path):
            if target not in parents or signature(old, source) != signature(
                reading, target
            ):
                return False
            target = parents[target].head
        if target != reading.roots[0]:
            return False
    return True


def bounded(rows):
    # Never select from a partial product, even if it contained one answer.
    for count, row in enumerate(rows, 1):
        charge("structure")
        if count > MAX_ALTERNATIVES:
            raise AnalysisBudgetExceeded("parallel readings")
        yield row


MAX_ALTERNATIVES = 1024


def complete(old, reading, remnant):
    (root,) = reading.roots
    verb = reading.morphology[root]
    if verb.pos != "VERB" or verb.mood != "indc" or len(frame(reading)) < 2:
        return
    dashes = [j for j, w in enumerate(remnant) if w.surface in DASHES]
    if len(dashes) > 1 or not remnant:
        return
    if not dashes and any(finite(f) for w in remnant for f in w.domain):
        # An overt predicate governs its own dependents. Only nouns can
        # be projected here and the local grammar rechecks their cases.
        for row, bindings in bounded(expansions(remnant, old, reading)):
            if not bindings:
                continue
            for result in solve(row):
                if matches(reading, result, bindings):
                    yield row, result
        return
    seen = set()
    for j, w in enumerate(remnant):
        for actor in w.domain:
            if (
                actor.pos not in {"NOUN", "NPRO"}
                or actor.case != "nomn"
                or actor.correction
            ):
                continue
            for surface in agreement_word(old[root], verb, actor):
                explicit = list(remnant)
                explicit[j] = replace(w, domain=(actor,))
                pos = dashes[0] if dashes else j + 1
                pred = inherited(surface, old[root], verb)
                explicit[pos : pos + len(dashes)] = [pred]
                for row, path in bounded(expansions(tuple(explicit), old, reading)):
                    if (row, path) in seen:
                        continue
                    seen.add((row, path))
                    for result in solve(row):
                        if not any(
                            a.label == "nsubj" and row[a.dependent].index == w.index
                            for a in result.arcs
                        ):
                            continue
                        if matches(reading, result, path):
                            yield row, result


def alternatives(words, groups, base):
    choices = []
    for sep, begin, end in groups:
        rows = tuple(
            (words[sep:begin], row, r)
            for row, r in bounded(complete(*base, words[begin:end]))
        )
        if not rows:
            return
        choices.append(rows)
    yield from product(*choices)


def assemble(parts):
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
        forms.extend(reading.morphology)
        edges = tuple(
            replace(a, head=a.head + offset, dependent=a.dependent + offset)
            for a in reading.arcs
        )
        arcs.extend(edges)
        roots.append(offset + reading.roots[0])
        ids = tuple(range(offset, len(words)))
        leaves[ids] = (
            dict(zip(ids, reading.morphology, strict=True)),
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
    if len(rows) == 1:
        return rows[0]
    return False


def project(prefix, source, choose, report):
    tokens = prefix.tokens
    words = tuple(
        Word(t.surface, i, d)
        for i, (t, d) in enumerate(zip(tokens, prefix.domains, strict=True))
    )
    marked = any(w.surface in DASHES for w in words)
    if not marked and not any(w.surface == "," for w in words):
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
            elif marked and any(z.surface in DASHES for z in words[i + 1 :]):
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
    if not marked and len(groups) == 2 and cuts[0][1] - cuts[0][0] == 2:
        first = 1
    if not first:
        return
    explicit = []
    for sep, lo, hi in groups[:first]:
        row = words[lo:hi]
        if not row:
            return
        explicit.append([(words[sep:lo], row, r) for r in solve(row)])
    options = {}
    for parts in bounded(product(*explicit)):
        for rest in bounded(alternatives(words, groups[first:], parts[-1][1:])):
            row, r, leaves = assemble((*parts, *rest))
            if len(options) >= MAX_ALTERNATIVES:
                raise AnalysisBudgetExceeded("parallel alternatives")
            options[row, r] = leaves
    if not options:
        return
    selected = select_alignment(
        prefix, [(row, r, leaves) for (row, r), leaves in options.items()], choose
    )
    if selected is False:
        report("AMBIGUOUS", "parallel alignment")
        return
    if selected is None:
        return
    row, r, leaves = selected
    positions = tuple(materialize(row))
    local = PrefixPairs()
    for t, f in zip(positions, r.morphology, strict=True):
        local.append(t, (f,))
    regions = []

    def remap(l, h, *args):
        indices = [w.index for w in row[l : h + 1] if not w.inherited] or [row[l].index]
        return choose(min(indices), max(indices), *args)

    resolved = nested(local, lambda ids: leaves.get(tuple(ids)), remap, regions)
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
    for row, result in complete(old, prior.reading, rest):
        origins = tuple(
            (
                prior.source[0] if w.inherited else source[0],
                tokens[w.index].start,
                tokens[w.index].end,
            )
            for w in row
        )
        yield Recovery(
            prior.source,
            origins,
            tuple(materialize(row)),
            result,
            None,
            tuple(j for j, w in enumerate(row) if w.inherited),
        )
