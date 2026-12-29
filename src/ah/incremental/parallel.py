"""Align remnants against a complete clause, keeping a source for each word."""

from dataclasses import replace

from ah.russian_grammar.parser import Occurrence

from .compiler import Reading
from .ellipsis import Recovery
from .morphology import analyzer, original_readings
from .prefix_pairs import PrefixPairs
from .scopes import Scope, clause


def agreement_word(token, verb, subject):
    tags = {subject.number}
    if verb.pos == "NOUN":
        tags.add(verb.case)
    elif verb.pos == "ADJF" or verb.pos in {"ADJS", "PRTS"} or verb.tense == "past":
        if verb.pos == "ADJF":
            tags.add(verb.case)
        if subject.number == "sing":
            tags.add(subject.gender)
    else:
        tags.add(subject.person or "3per")
    if None in tags:
        return
    for p in analyzer().parse(token.surface):
        if (
            p.normal_form != verb.lemma
            or p.tag.POS != verb.pos
            or p.tag.tense != verb.tense
        ):
            continue
        variant = p.inflect(tags)
        if variant:
            yield variant.word


def verify_sources(recovery, history):
    for j, ((source, left, right), token) in enumerate(
        zip(recovery.fragments, recovery.tokens, strict=True)
    ):
        original = history[source][1][left:right]
        if j in recovery.inherited:
            form = recovery.reading.morphology[j]
            form = getattr(form, "infinitive", form)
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
    nominal = verb.pos in {"ADJS", "PRTS", "ADJF", "NOUN"}
    if not nominal and (verb.pos != "VERB" or verb.mood != "indc"):
        return
    if any(
        a.label
        not in {
            "cc",
            "conj",
            "punct",
            "obj",
            "nsubj",
            "nsubj:pass",
            "amod",
            "flat",
            "nmod",
        }
        for a in reading.arcs
    ):
        return
    clauses = [a for a in reading.arcs if a.head == root]
    if not any(a.label in {"nsubj", "nsubj:pass"} for a in clauses):
        return
    role = next((a.label for a in clauses if a.dependent == series.head), None)
    if role not in {"nsubj", "nsubj:pass", "obj"} or (
        nominal and any(a.label != role for a in clauses)
    ):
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
            if role in {"nsubj", "nsubj:pass"}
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
                    and f.pos == verb.pos
                    and f.tense == verb.tense
                    and f.transitivity == verb.transitivity
                )
                if not variants:
                    return
                local.append(t, variants)
            else:
                local.append(t, (forms[j],))
        if nominal:
            from .centres import complete_centre

            projected = complete_centre(local)
            if not projected:
                return
            parsed = projected.morphology, projected.arcs, projected.roots[0]
        else:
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
