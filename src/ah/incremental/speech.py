from .probe_templates import Question
from dataclasses import dataclass

from .morphology import analyzer, lexical_readings
from .prefix_pairs import finite
from .segmentation import source_tokens


@dataclass(frozen=True)
class Edit:
    start: int
    end: int
    value: str
    kind: str

    def apply(self, text):
        if not 0 <= self.start <= self.end <= len(text):
            raise ValueError("Invalid source range")
        return text[: self.start] + self.value + text[self.end :]


def alternatives(text):
    engine = analyzer()
    tokens = source_tokens(text)
    domains = [lexical_readings(t) for t in tokens]
    seen = set()

    def has_verb(start, end):
        return any(
            finite(f) and not f.correction for d in domains[start:end] for f in d
        )

    for i, token in enumerate(tokens):
        word = token.surface
        if not word.isalpha():
            continue
        if not engine.word_is_known(word):
            for form in domains[i]:
                if form.correction:
                    yield Edit(token.start, token.end, form.correction, "Орфография")
            for j in range(2, len(word) - 1):
                if engine.word_is_known(word[:j]) and engine.word_is_known(word[j:]):
                    yield Edit(token.start + j, token.start + j, " ", "Разделение")
        if i and tokens[i - 1].surface.isalpha():
            prev = tokens[i - 1]
            if word.casefold() == prev.surface.casefold():
                yield Edit(prev.start, token.start, "", "Повтор")
            if engine.word_is_known(prev.surface + word):
                yield Edit(prev.end, token.start, "", "Склейка")
        if any(f.pos == "INTJ" for f in domains[i]) and not any(
            f.pos == "CONJ" for f in domains[i]
        ):
            yield Edit(token.start, token.end, "", "Междометие")
        if i > 1 and tokens[i - 1].surface in {",", "—", "–"}:
            if any(
                a.pos == b.pos
                and a.case == b.case
                and a.pos in {"ADVB", "NOUN", "NUMR", "ADJF", "VERB"}
                for a in domains[i - 2]
                for b in domains[i]
                if not a.correction and not b.correction
            ):
                yield Edit(tokens[i - 2].start, token.start, "", "Самоисправление")
        if not i or not any(
            f.case == "nomn" and f.pos in {"NPRO", "NOUN"} and not f.correction
            for f in domains[i]
        ):
            continue
        if tokens[i - 1].surface in {".", "?", "!"}:
            continue
        j = i - 1 if tokens[i - 1].surface in {",", ";"} else i
        if (
            j
            and has_verb(0, j)
            and has_verb(i, len(tokens))
            and tokens[j - 1].end not in seen
        ):
            seen.add(tokens[j - 1].end)
            yield Edit(tokens[j - 1].end, token.start, ". ", "Независимые сообщения")


def proposals(text):
    return {
        e.apply(text): e
        for e in alternatives(text)
        if e.apply(text).strip() and e.apply(text) != text
    }


class InputStream:
    def __init__(self, driver, turn):
        self.stream = driver.portions(turn)
        self.ordinal = 0

    @property
    def closed(self):
        return self.stream.closed

    def feed(self, text):
        result = self.stream.feed(self.ordinal, text)
        self.ordinal += 1
        return result

    def finish(self):
        return self.stream.finish(self.ordinal)


def boundary_candidates(tokens):
    from .groups import delimit

    if (
        len(tokens) < 4
        or any(t.surface in {".", "?", "!", ":", ";"} for t in tokens[:-1])
        or tokens[-1].surface == "?"
    ):
        return ()
    stack = []
    domains = []
    for token in tokens:
        delimit(stack, token.surface)
        if stack:
            return ()
        domains.append([f for f in lexical_readings(token) if not f.correction])
    heads = [i for i, d in enumerate(domains) if any(finite(f) for f in d)]
    if len(heads) < 2:
        return ()
    results = []
    for left, right in zip(heads, heads[1:], strict=False):
        if any(f.pos == "CONJ" for d in domains[:right] for f in d):
            continue
        for i in range(left + 1, right):
            if not any(
                f.case == "nomn" and f.pos in {"NPRO", "NOUN"} for f in domains[i]
            ):
                continue
            comma = tokens[i - 1].surface == ","
            if not comma and i != left + 1:
                continue
            if (
                not comma
                and not any(f.pos == "NPRO" for f in domains[i])
                and not any(
                    f.case == "nomn" and f.pos in {"NPRO", "NOUN"}
                    for d in domains[:left]
                    for f in d
                )
            ):
                continue
            results.append((i - int(comma), i))
    return tuple(results)


def separate(tokens, text, turn, selector):
    from .probes import ask

    if turn.replacement or turn.reply_to or turn.function != "AUTO" or not selector:
        return (), ()
    options = boundary_candidates(tokens)
    if not options:
        return (), ()
    probes = []
    breaks = []
    for j, i in options:
        probe, answer = ask(
            selector,
            turn.source,
            (tokens[j - 1].start, tokens[i].end),
            text[tokens[0].start:tokens[-1].end],
            Question('Do two independent utterances meet before «{}» at {}? Keep shared scope and coordinated clauses together.', (tokens[i].surface, tokens[i].start,)),
            ("Two independent utterances", "One construction"),
            slot="boundary",
            offset=tokens[0].start,
            grounds=("finite_predicates", "nominative"),
        )
        probes.append(probe)
        if answer == "1":
            breaks.append((j, i))
    return breaks, probes
