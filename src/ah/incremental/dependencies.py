from .grammar import COORDINATORS
from .centres import predicative_link
from dataclasses import dataclass

from ah.russian_grammar.rules import attribute_agrees
from ah.russian_grammar.predication import INSTRUMENTAL_COPULAS
from ah.temporal.normalizer import _RU_MONTHS, TemporalNormalizer
from .morphology import original_readings
from .prefix_pairs import NOMINAL, PROPER_NAME, finite, relations


@dataclass(frozen=True, slots=True)
class Link:
    head: int
    dependent: int
    label: str
    rule: str
    requires: str = ""


def nominal(form):
    return form.pos in NOMINAL or form.pos == "ADJF" and "Subx" in form.grammemes


def name(form, word):
    return (
        bool(form.grammemes & PROPER_NAME) or word[:1].isupper() and form.pos == "NOUN"
    )


def matching(a, b):
    return all(
        not x or not y or x == y for x, y in ((a.number, b.number), (a.case, b.case))
    )


def calendar_month(form):
    return (form.pos == "NOUN" and form.case == "gent" and form.number == "sing"
            and form.lemma in _RU_MONTHS and not form.grammemes & PROPER_NAME)


def calendar_end(tokens, month_index):
    end = month_index + 1
    if end < len(tokens) and len(tokens[end].surface) == 4 and tokens[end].surface.isdecimal():
        end += 1
        if end < len(tokens) and TemporalNormalizer._DAY_MONTH_YEAR.fullmatch(
            " ".join(t.surface for t in tokens[month_index-1:end+1])
        ):
            end += 1
    return end


def valid_calendar(tokens, start, end, month_index):
    if month_index != start + 1 or end - start not in {2, 3, 4}:
        return False
    if calendar_end(tokens, month_index) != end:
        return False
    text = " ".join(t.surface for t in tokens[start:end])
    # A missing year permits leap day. The validation year is never stored.
    if end - start == 2:
        text += " 2000"
    try:
        return TemporalNormalizer()._parse_point(text) is not None
    except ValueError:
        return False


def local(tokens, h, d, a, b):
    left = tokens[h].surface
    right = tokens[d].surface
    if calendar_month(a) and "NUMB" in b.grammemes and right.isdecimal():
        if d + 1 == h and len(right) <= 2:
            yield "calendar_day", "calendar_day", "leaf"
        if d == h + 1 and len(right) == 4:
            yield "calendar_year", "calendar_year", "leaf"
    if (finite(a) or a.pos in {"ADJS", "PRTS", "INFN"}) and calendar_month(b):
        yield "obl:calendar", "calendar_modifier", "calendar"
    for label, rule in relations(a, b):
        if label == "neg":
            if d + 1 == h:
                yield "advmod", rule, ""
        elif label == "case":
            if d < h:
                yield label, rule, ""
        elif label == "nummod":
            if d + 1 == h:
                yield "nummod:gov" if a.case == "gent" else label, rule, ""
        elif label == "flat":
            if h + 1 == d:
                yield "flat:name", rule, ""
        elif rule == "genitive":
            if h < d:
                yield label, rule, "bare"
        elif rule == "pp":
            yield label, rule, "case"
        elif label == "compound":
            if d + 1 == h:
                yield label, rule, ""
        else:
            yield label, rule, "bare" if nominal(b) else ""
    if nominal(a):
        if b.pos in {"ADJF", "PRTF"} and attribute_agrees(b, a):
            if "Apro" in b.grammemes and "Subx" not in b.grammemes:
                yield "det", "pronominal_attribute", ""
            if b.pos == "PRTF":
                yield "amod", "participle_agreement", "simple"
        if h < d and nominal(b):
            if (
                d == h + 2
                and tokens[h + 1].surface in {"-", "‑", "‐"}
                and name(a, left)
                and name(b, right)
            ):
                yield "nmod", "hyphenated_name", "hyphen"
            if name(b, right) and (
                a.case == b.case or not b.case or b.case == "nomn" or b.opaque
            ):
                if name(a, left) and matching(a, b):
                    yield "flat:name", "name_sequence", "bare"
                else:
                    yield "appos", "nominal_designation", "bare"
            elif matching(a, b) and any(
                t.surface in {",", "(", "—", "--"} for t in tokens[h + 1 : d]
            ):
                yield "appos", "detached_nominal", "bare"
        if d + 1 == h and ("NUMB" in b.grammemes or b.pos == "NUMR"):
            if a.case not in {"nomn", "accs", "gent"}:
                yield "nummod", "oblique_count", ""
            if right.isdecimal() and len(right) == 4 and a.number == "sing":
                yield "amod", "numeric_attribute", ""
        if b.pos == "PRCL" and d + 1 == h and b.lemma != "не":
            yield "advmod", "focus", ""
    if finite(a) and nominal(b):
        if b.case in {"datv", "ablt"} and a.transitivity == "intr":
            yield "obj", "indirect_government", "bare"
        if a.transitivity == "tran" and b.case == "gent":
            yield "obj", "counted_object", "count"
            if h and tokens[h - 1].surface.casefold() == "не":
                yield "obj", "negative_genitive", "bare"
        if b.case == "gent":
            yield "obl", "quantity", "count"
        if b.case in {"loct", "loc2"}:
            yield "obl:tmod", "dated_oblique", "date"
    if a.pos in {"ADJF", "PRTF", "ADJS", "ADVB"} and b.pos == "ADVB" and d + 1 == h:
        yield "advmod", "degree", ""
    if finite(a) and b.pos == "PRCL" and b.lemma != "не":
        yield "advmod", "particle", ""


def coordination(tokens, h, d, a, b, coordinators):
    word = tokens[d].surface
    if "NUMB" in a.grammemes:
        if d + 1 == h and d in coordinators and b.pos == "CONJ":
            yield "cc", "numeric_coordinator", ""
        if h < d and "NUMB" in b.grammemes:
            if d - 1 in coordinators:
                yield "conj", "numeric_series", "cc"
            elif h + 2 == d and tokens[h + 1].surface == ",":
                yield "conj", "numeric_series", ""
        if d + 1 == h and word == ",":
            yield "punct", "numeric_separator", ""
        return
    if nominal(a) and a.number == "plur" and "NUMB" in b.grammemes and d + 2 < h:
        if tokens[h - 1].surface.isdecimal() and any(d < j < h for j in coordinators):
            yield "amod", "ordinal_series", "series"
    if a.pos not in {
        "NOUN",
        "NPRO",
        "ADJF",
        "ADJS",
        "ADVB",
        "VERB",
        "INFN",
        "PRTF",
        "PRTS",
        "GRND",
        "NUMR",
        "PRED",
    }:
        return
    if d in coordinators and (b.pos == "CONJ" or word == "+") and d < h:
        if not any(
            j in coordinators or tokens[j].surface in {",", ";", ":"}
            for j in range(d + 1, h)
        ):
            yield "cc", "coordinator", ""
    if (
        b.pos is None
        and not any(ch.isalnum() for ch in word)
        and word not in {"+", "%"}
        or word in {"&#39;&#39;", "&apos;&apos;"}
    ):
        between = tokens[min(h, d) + 1 : max(h, d)]
        if any(t.surface in {",", ";", ":", "--", "—"} for t in between):
            return
        if word in {",", ";", ":"}:
            if h > d or a.pos in {"VERB", "NOUN", "ADJS", "PRTS", "PRTF"}:
                yield "punct", "clause_boundary", ""
        elif (
            word in {"(", "[", "{"}
            and d + 1 < len(tokens)
            and tokens[d + 1].surface in {")", "]", "}"}
        ):
            if h == d - 1:
                yield "punct", "empty_pair", ""
        elif word in {"-", "‑", "‐"} and abs(h - d) != 1:
            return
        elif word in {"«", "„", "(", "["} and h < d:
            return
        elif (
            word in {"»", ")", "]"}
            and h > d
            and d
            and tokens[d - 1].surface not in {"(", "["}
        ):
            return
        else:
            yield "punct", "group_boundary", ""
    if h >= d:
        return
    if nominal(a) and nominal(b):
        match = a.case == b.case or not a.case or not b.case
    elif a.pos == "ADJF" and b.pos == "ADJF":
        match = matching(a, b)
    else:
        match = a.pos == b.pos or {a.pos, b.pos} <= {"ADJF", "PRTF", "ADJS", "PRTS"}
    if not match:
        return
    if any(h < j < d for j in coordinators):
        yield "conj", "coordinated", "cc"
    if any(t.surface in {",", ";"} for t in tokens[h + 1 : d]):
        yield "conj", "enumeration", ""


def concord(a, b):
    return (not a.number or not b.number or a.number == b.number) and (
        a.number == "plur" or not a.gender or not b.gender or a.gender == b.gender
    )


def predication(tokens, h, d, a, b, coordinators, has_predicate):
    short = a.pos in {"ADJS", "PRTS"}
    secondary = a.pos in {"GRND", "PRTF", "INFN"}
    verbal = finite(a) or short or secondary or a.pos == "PRED"
    between = tokens[min(h, d) + 1 : max(h, d)]
    separated = any(t.surface in {",", ":", ";"} for t in between)
    if nominal(a) and b.pos == "PRTF" and attribute_agrees(b, a):
        yield "acl", "participial_modifier", ""
    if (
        nominal(a)
        and finite(b)
        and h < d
        and separated
        and any(
            any(
                f.lemma == "который" and concord(a, f) or "Ques" in f.grammemes
                for f in original_readings(t)
                if not f.correction
            )
            for t in between
        )
    ):
        yield "acl:relcl", "relative_clause", ""
    if (
        d < h
        and not separated
        and a.case == "nomn"
        and nominal(b)
        and predicative_link(h, d, a, b)
    ):
        yield "nsubj", "zero_copula", "bare"
    if a.pos == "ADJF" and has_predicate and a.case in {"nomn", "ablt"} and "Apro" not in a.grammemes:
        if finite(b) and concord(a, b) and (
            b.lemma == "быть" or a.case == "ablt" and b.lemma in INSTRUMENTAL_COPULAS
        ):
            yield "cop", "adjectival_copula", "leaf"
        if nominal(b) and b.case == "nomn" and concord(a, b):
            yield "nsubj", "adjectival_subject", "bare"
    if not verbal:
        return
    if short and finite(b) and b.lemma == "быть" and concord(a, b):
        yield ("aux:pass" if a.pos == "PRTS" else "cop"), "auxiliary", "leaf"
    if (
        (short or secondary or a.pos == "PRED")
        and b.pos in {"ADVB", "PRCL"}
        and (b.lemma != "не" or d + 1 == h)
        and d not in coordinators
    ):
        yield "advmod", "predicate_modifier", ""
    if nominal(b):
        if short and (predicative_link(h, d, a, b) or b.open_nominal and concord(a, b)):
            yield (
                ("nsubj:pass" if a.pos == "PRTS" else "nsubj"),
                "short_subject",
                "bare",
            )
        if (
            secondary
            and a.transitivity == "tran"
            and (b.case == "accs" or b.open_nominal)
        ):
            yield "obj", "dependent_object", "bare"
        if short or secondary:
            if b.case in {"ablt", "datv"}:
                yield "obl", "dependent_oblique", "bare"
            if b.case == "ablt" and a.pos == "PRTS":
                yield "obl:agent", "passive_agent", "bare"
            if b.case:
                yield "obl", "governed_modifier", "case"
                if b.case in {"loct", "loc2"}:
                    yield "obl:tmod", "dated_modifier", "date"
        if b.case == "ablt" and (finite(a) or a.pos == "PRTS"):
            yield "xcomp", "instrumental_predicate", "bare"
    if b.pos == "INFN" and (finite(a) or short or a.pos == "PRED"):
        yield "xcomp", "infinitive_complement", ""
    if b.pos == "GRND" and separated and (finite(a) or short or a.pos == "INFN"):
        yield "advcl", "converb", ""
    if b.pos == "CONJ" and d not in coordinators and d < h:
        yield "mark", "subordinator", ""
    if finite(b) and separated:
        yield "advcl", "subordinate_clause", "marked"
        if h < d:
            yield "ccomp", "content_clause", "marked"


def compile_links(tokens, previous=None, *, lexical=None):
    forms = []
    by_word = []
    for i, token in enumerate(tokens):
        readings = original_readings(token) if lexical is None else lexical[i]
        domain = []
        for f in readings:
            if f.correction:
                continue
            domain.append(len(forms))
            forms.append((i, f))
        by_word.append(domain)
    coordinators = {
        i
        for i, f in forms
        if (
            f.pos == "CONJ"
            and f.lemma in COORDINATORS
        )
        or tokens[i].surface == "+"
    }
    has_predicate = any(
        finite(f) or f.pos in {"ADJS", "PRTS", "PRED"} for i, f in forms
    )
    links = set()
    reuse = 0
    if previous is not None and previous.has_predicate == has_predicate:
        for old, new in zip(previous.tokens, tokens):
            if old != new:
                break
            reuse += 1
        if reuse and tokens[reuse - 1].surface in {"(", "[", "{"}:
            reuse -= 1
        limit = sum(len(words) for words in by_word[:reuse])
        if forms[:limit] != previous.forms[:limit]:
            reuse = 0
        else:
            links.update(
                link
                for link in previous.links
                if max(link.head, link.dependent) < limit
            )
    checks = 0
    roots = set()
    for head, (h, a) in enumerate(forms):
        if (
            finite(a)
            or a.pos in {"ADJS", "PRTS", "PRED"}
            or not has_predicate
            and (
                a.pos == "NOUN"
                or a.pos == "ADJF"
                and a.case == "nomn"
                or a.pos == "INFN"
            )
        ):
            roots.add(head)
        for dependent, (d, b) in enumerate(forms):
            if h == d or max(h, d) < reuse:
                continue
            from .costs import charge
            charge("features")
            checks += 1
            for label, rule, requires in local(tokens, h, d, a, b):
                links.add(Link(head, dependent, label, rule, requires))
            for label, rule, requires in coordination(tokens, h, d, a, b, coordinators):
                links.add(Link(head, dependent, label, rule, requires))
            for label, rule, requires in predication(
                tokens, h, d, a, b, coordinators, has_predicate
            ):
                links.add(Link(head, dependent, label, rule, requires))
    roots.update(link.head for link in links if link.rule == "adjectival_copula")
    return forms, by_word, links, roots, has_predicate, checks


def designations(tokens, domains):
    """Reuse nominal designation rules only across agreeing attributes."""
    from .prefix_pairs import Arc
    for d, domain in enumerate(domains):
        if not tokens[d].surface[:1].isupper():
            continue
        for b in domain:
            if b.pos != "NOUN" or b.correction:
                continue
            for h in range(d - 1, -1, -1):
                for a in domains[h]:
                    if a.pos != "NOUN" or a.correction or a.grammemes & PROPER_NAME:
                        continue
                    if b.grammemes & PROPER_NAME and a.case != b.case:
                        continue
                    if (
                        b.grammemes & PROPER_NAME
                        and a.case == b.case
                        and matching(a, b)
                    ) or ("appos", "nominal_designation", "bare") in local(
                        tokens, h, d, a, b
                    ):
                        if (
                            b.grammemes & PROPER_NAME
                            and a.case == "nomn"
                            and matching(a, b)
                            and a.animacy == b.animacy == "anim"
                            and a.gender
                            and b.gender
                            and a.gender != b.gender
                        ):
                            yield Arc(d, h, "appos", b, a, "nominal_designation")
                        else:
                            yield Arc(h, d, "appos", a, b, "nominal_designation")
                if not any(f.pos == "ADJF" and attribute_agrees(f, b) for f in domains[h]):
                    break
