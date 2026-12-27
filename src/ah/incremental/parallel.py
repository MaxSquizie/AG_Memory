"""Align remnants against a complete clause, keeping a source for each word."""

from dataclasses import replace

from ah.russian_grammar.ellipsis import _noun_paradigm, gapped_leaves
from ah.russian_grammar.parser import Link, Occurrence
from ah.russian_grammar.prepositions import DASHES

from .compiler import Reading
from .costs import charge
from .ellipsis import Recovery
from .grammar import ADDITIVE, ALTERNATIVE
from .morphology import analyzer, original_readings
from .prefix_pairs import PrefixPairs, finite
from .scopes import Scope, clause


def agreement_word(token, verb, subject):
    tags = {subject.number}
    if verb.tense == "past":
        if subject.number == "sing":
            tags.add(subject.gender)
    else:
        tags.add(subject.person or "3per")
    if None in tags:
        return
    for p in analyzer().parse(token.surface):
        if (
            p.normal_form != verb.lemma
            or p.tag.POS != "VERB"
            or p.tag.tense != verb.tense
        ):
            continue
        variant = p.inflect(tags)
        if variant:
            yield variant.word


def restored_noun(token, lemma, form):
    for p in _noun_paradigm(token.surface, lemma):
        if (
            p.tag.case == form.case
            and p.tag.number == form.number
            and p.tag.gender == form.gender
        ):
            return p.word


def parallel(prefix, source, narrow, choose):
    tokens, domains = prefix.tokens, prefix.domains
    if len(tokens) < 5:
        return
    for split in range(2, len(tokens) - 2):
        marker = next(
            (
                f
                for f in domains[split]
                if f.pos == "CONJ"
                and not f.correction
                and f.lemma in ADDITIVE | ALTERNATIVE
            ),
            None,
        )
        if not marker:
            continue
        start = split + 1
        end = split - int(tokens[split - 1].surface == ",")
        if any(
            finite(f) and not f.correction for ds in domains[start:] for f in ds
        ) and not any(f.pos == "ADJF" and not f.correction for f in domains[-1]):
            continue
        if (
            not any(t.surface in DASHES for t in tokens[start:])
            and end == split
            and not any(f.pos == "ADJF" for f in domains[-1])
        ):
            continue
        left = clause(prefix, list(range(end)), narrow)
        if not left:
            return
        return align(prefix, source, left, marker, split, start, choose=choose)


def continuation(step, prefix, source, begin):
    from types import SimpleNamespace

    prior = step.decision.reading
    (root,) = prior.roots
    forms = dict(enumerate(prior.morphology))
    combined = SimpleNamespace(
        tokens=(*step.tokens, *prefix.tokens[begin:]),
        domains=(*((f,) for f in prior.morphology), *prefix.domains[begin:]),
    )
    return align(
        combined,
        source,
        (forms, prior.arcs, root),
        None,
        None,
        len(step.tokens),
        step.decision.source,
    )


def align(prefix, source, left, marker, split, start, previous=None, choose=None):
    tokens, domains = prefix.tokens, prefix.domains
    forms, arcs, root = left
    if any(a.label not in {"obj", "nsubj", "amod", "nmod", "flat"} for a in arcs):
        return
    links = [None] * start
    verb = forms[root]
    links[root] = Link("predicate", verb.lemma, None, "V2", morphology=verb)
    for a in arcs:
        f = forms[a.dependent]
        role = {"obj": "object", "nsubj": "subject", "amod": "attribute"}.get(
            a.label, a.label
        )
        links[a.dependent] = Link(role, f.lemma, a.head, a.rule, f.case, morphology=f)

    def leaves(begin, end):
        parsed = clause(prefix, list(range(begin, end)))
        if not parsed:
            return
        local, edges, head = parsed
        if not all(a.label in {"nsubj", "amod"} for a in edges):
            return
        body = {
            head: Link(
                "predicate", local[head].lemma, None, "V2", morphology=local[head]
            )
        }
        for a in edges:
            f = local[a.dependent]
            body[a.dependent] = Link(
                "subject" if a.label == "nsubj" else "attribute",
                f.lemma,
                a.head,
                a.rule,
                f.case,
                morphology=f,
            )
        yield tuple(body[j] for j in range(begin, end)), head

    candidates = {}
    for tail, head in gapped_leaves(
        tokens, start, len(tokens), links, root, 256, leaves
    ):
        charge("structure")
        explicit = tail[head - start].rule == "V2"
        subject = next(
            (j for j, x in enumerate(tail, start) if x.role == "subject"), head
        )
        for actor in domains[subject]:
            if (
                actor.pos not in {"NOUN", "NPRO"}
                or actor.case != "nomn"
                or actor.correction
            ):
                continue
            for word in (
                (None,) if explicit else agreement_word(tokens[root], verb, actor)
            ):
                result = build(
                    prefix,
                    source,
                    forms,
                    arcs,
                    root,
                    marker,
                    split,
                    start,
                    tail,
                    head,
                    subject,
                    actor,
                    word,
                    previous,
                )
                if result:
                    candidates[result] = None
    from .probe_templates import Axis, form_rows

    for j in range(start, len(tokens)):
        if len(candidates) < 2 or not choose:
            break
        position = (source[0], tokens[j].start, tokens[j].end)
        groups = {}
        for candidate in candidates:
            if position not in candidate.fragments:
                break
            value = candidate.reading.morphology[candidate.fragments.index(position)]
            groups.setdefault(value, []).append(candidate)
        else:
            if len(groups) > 1:
                pick = choose(
                    j, j, "morphology", Axis.MORPHOLOGY, form_rows(tuple(groups))
                )
                if pick is None:
                    return
                candidates = dict.fromkeys(list(groups.values())[pick])
    if len(candidates) == 1:
        return next(iter(candidates))


def build(
    prefix,
    source,
    forms,
    arcs,
    root,
    marker,
    split,
    start,
    tail,
    head,
    subject,
    actor,
    word,
    previous,
):
    tokens, domains = prefix.tokens, prefix.domains
    # The expanded coordinates exist only inside this fragment. Every token
    # maps to an original span, including the inherited verb and noun.
    pieces = (
        [
            (
                t.surface,
                j,
                (forms[j],) if j in forms else (marker,) if j == split else domains[j],
            )
            for j, t in enumerate(tokens[:start])
        ]
        if not previous
        else []
    )
    boundary = len(pieces)
    synthetic = []
    gap = None
    for j, x in enumerate(tail, start):
        if j == head and word is not None:
            if x.rule == "GAP.REMNANT":
                pieces.append((tokens[j].surface, j, (actor,)))
            synthetic.append(len(pieces))
            pieces.append((word, root, None))
            continue
        possible = tuple(
            f
            for f in domains[j]
            if not f.correction
            and f.lemma == x.lemma
            and (not x.case or f.case == x.case)
        )
        pieces.append((tokens[j].surface, j, (actor,) if j == subject else possible))
        if x.rule in {"GAP.ATTR", "GAP.COUNT"}:
            gap = x
        if gap and j == len(tokens) - 1:
            src = gap.ellipsis_source
            noun = restored_noun(tokens[src], forms[src].lemma, gap.noun_form)
            if not noun:
                return
            synthetic.append(len(pieces))
            pieces.append((noun, src, None))
    local = PrefixPairs()
    positions = []
    fragments = []
    offset = 0
    for k, (surface, index, domain) in enumerate(pieces):
        t = Occurrence(surface, offset, offset + len(surface))
        positions.append(t)
        offset = t.end + 1
        fragments.append(
            (
                previous[0] if previous and index < start else source[0],
                tokens[index].start,
                tokens[index].end,
            )
        )
        if k < boundary:
            continue
        if domain is None:
            original = forms[index]
            domain = tuple(
                f
                for f in original_readings(t)
                if f.lemma == original.lemma
                and f.pos == original.pos
                and f.tense == original.tense
                and f.transitivity == original.transitivity
            )
        if not domain:
            return
        local.append(t, domain)
    parsed = clause(local, range(len(local.tokens)))
    if not parsed:
        return
    right, edges, r = parsed
    if (
        r + boundary != synthetic[0]
        if word is not None
        else pieces[r + boundary][1] != head
    ) or sorted(a.label for a in edges if a.head == r) != ["nsubj", "obj"]:
        return
    if not any(
        a.label == "nsubj" and pieces[a.dependent + boundary][1] == subject
        for a in edges
    ):
        return
    if previous:
        reading = Reading(tuple(right[j] for j in range(len(right))), edges, (r,), ())
        return Recovery(
            previous,
            tuple(fragments),
            tuple(positions),
            reading,
            None,
            tuple(synthetic),
        )
    all_forms = tuple(d[0] for _, _, d in pieces[:start]) + tuple(
        right[j] for j in range(len(right))
    )
    edges = tuple(
        replace(a, head=a.head + start, dependent=a.dependent + start) for a in edges
    )
    roots = (root, r + start)
    reading = Reading(all_forms, arcs + edges, roots, ())
    scope = Scope("OR" if marker.lemma in ALTERNATIVE else "AND", (split,), roots)
    return Recovery(
        (source[0], tokens[0].start, tokens[max(forms)].end),
        tuple(fragments),
        tuple(positions),
        reading,
        scope,
        tuple(synthetic),
    )


def verify_sources(recovery, history):
    for j, ((source, left, right), token) in enumerate(
        zip(recovery.fragments, recovery.tokens, strict=True)
    ):
        original = history[source][1][left:right]
        if j in recovery.inherited:
            form = recovery.reading.morphology[j]
            if any(
                p.normal_form == form.lemma
                and p.tag.POS == form.pos
                and any(v.word == token.surface.lower() for v in p.lexeme)
                for p in analyzer().parse(original)
            ):
                continue
        elif original == token.surface:
            continue
        raise ValueError("SOURCE_CHANGED")


def distribute_series(prefix, source, reading, series):
    """Expand a distributive reading only after checking each projected clause."""
    from .groups import connected_members
    from .prefix_pairs import Arc

    (root,) = reading.roots
    forms = reading.morphology
    verb = forms[root]
    if verb.pos != "VERB" or verb.mood != "indc":
        return
    if any(
        a.label not in {"cc", "conj", "punct", "obj", "nsubj", "amod", "flat", "nmod"}
        for a in reading.arcs
    ):
        return
    clauses = [a for a in reading.arcs if a.head == root]
    if not any(a.label == "nsubj" for a in clauses):
        return
    role = next((a.label for a in clauses if a.dependent == series.head), None)
    if role not in {"nsubj", "obj"}:
        return
    parts = [
        series.head,
        *(
            a.dependent
            for a in reading.arcs
            if a.head == series.head and a.label == "conj"
        ),
    ]
    inside = tuple(
        a
        for a in reading.arcs
        if a.head != root and a.label not in {"cc", "conj", "punct"}
    )
    markers = sorted(a.dependent for a in reading.arcs if a.label in {"cc", "punct"})
    words = []
    indices = {}
    roots = []
    for part in parts:
        actor = (
            part
            if role == "nsubj"
            else next(a.dependent for a in clauses if a.label == "nsubj")
        )
        word = next(agreement_word(prefix.tokens[root], verb, forms[actor]), None)
        if not word:
            return
        local = PrefixPairs()
        original = [*connected_members(inside, actor), root]
        for a in clauses:
            if a.label == "obj":
                original.extend(
                    connected_members(inside, part if role == "obj" else a.dependent)
                )
        offset = 0
        for j in original:
            surface = word if j == root else prefix.tokens[j].surface
            t = Occurrence(surface, offset, offset + len(surface))
            offset = t.end + 1
            if j == root:
                variants = tuple(
                    f
                    for f in original_readings(t)
                    if f.lemma == verb.lemma
                    and f.tense == verb.tense
                    and f.transitivity == verb.transitivity
                )
                if not variants:
                    return
                local.append(t, variants)
            else:
                local.append(t, (forms[j],))
        parsed = clause(local, range(len(original)))
        if not parsed:
            return
        chosen, edges, r = parsed
        if original[r] != root or {
            (a.label, original[a.dependent]) for a in edges if a.head == r
        } != {(a.label, part if a.label == role else a.dependent) for a in clauses}:
            return
        if roots:
            for j in markers:
                if parts[len(roots) - 1] < j < part:
                    indices[j] = len(words)
                    words.append((prefix.tokens[j].surface, j, forms[j]))
        for j in original:
            if j == root:
                roots.append(len(words))
                words.append((word, j, chosen[r]))
            elif j not in indices:
                indices[j] = len(words)
                words.append((prefix.tokens[j].surface, j, forms[j]))
    tokens = []
    spans = []
    offset = 0
    for word, j, _ in words:
        tokens.append(Occurrence(word, offset, offset + len(word)))
        offset += len(word) + 1
        spans.append((source[0], prefix.tokens[j].start, prefix.tokens[j].end))
    arcs = [
        replace(a, head=indices[a.head], dependent=indices[a.dependent]) for a in inside
    ]
    for r, part in zip(roots, parts, strict=True):
        for a in clauses:
            target = part if a.label == role else a.dependent
            arcs.append(
                Arc(
                    r,
                    indices[target],
                    a.label,
                    words[r][2],
                    forms[target],
                    "distributed",
                )
            )
    result = Reading(tuple(f for _, _, f in words), tuple(arcs), tuple(roots), ())
    scope = Scope("AND", tuple(indices[j] for j in markers), tuple(roots))
    return Recovery(source, tuple(spans), tuple(tokens), result, scope, tuple(roots))
