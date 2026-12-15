import re
from dataclasses import dataclass
from functools import lru_cache

from pymorphy3 import MorphAnalyzer

from ah.russian_grammar.dictionary_search import indexed_candidates
from ah.russian_grammar.morphology import FEATURES, Morphology, from_tag
from ah.russian_grammar.parser import Occurrence
from ah.russian_grammar.prepositions import TOKEN


@lru_cache(maxsize=1)
def analyzer():
    return MorphAnalyzer()


@dataclass(frozen=True, kw_only=True)
class Morph(Morphology):
    lemma: str
    grammemes: frozenset[str] = frozenset()
    source: str = "fixture"
    correction: str | None = None

    @property
    def opaque(self) -> bool:
        return "Fixd" in self.grammemes and "Abbr" in self.grammemes


def occurrences(text: str) -> tuple[Occurrence, ...]:
    tokens = tuple(Occurrence(match[0], match.start(), match.end()) for match in TOKEN.finditer(text))
    end = len(tokens)
    while end and tokens[end - 1].surface in {".", "?", "!"}:
        end -= 1
    return tokens[:end]


@lru_cache(maxsize=8192)
def _readings(surface):
    engine = analyzer()
    surface = re.sub("[\\u0301\\u0341]", "", surface)
    variants = [(surface, None)]
    if surface.isalpha() and not engine.word_is_known(surface):
        variants.extend(
            (word, word) for word in indexed_candidates(engine, surface, max_distance=1, limit=float("inf"))
        )
    readings = []
    for spelling, correction in variants:
        parses = engine.parse(spelling)

        short = len(spelling) == 1 and spelling.islower()
        full = [p for p in parses if "Init" not in p.tag and not (short and "Abbr" in p.tag)]
        for parsed in full or parses:
            if correction and not parsed.is_known:
                continue
            form = from_tag(parsed.tag)
            values = {feature: getattr(form, feature) for feature in FEATURES}
            if form.pos == "NOUN" or (form.pos == "NPRO" and form.case == "nomn" and not form.person):
                values["person"] = "3per"
            readings.append(
                Morph(
                    lemma=parsed.normal_form,
                    grammemes=frozenset(map(str, parsed.tag.grammemes)),
                    source="dictionary" if parsed.is_known else "predicted",
                    correction=correction,
                    **values,
                )
            )
    return tuple(dict.fromkeys(readings))


def lexical_readings(token: Occurrence) -> tuple[Morph, ...]:
    return _readings(token.surface)
