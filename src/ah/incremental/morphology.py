import re
from dataclasses import dataclass
from functools import lru_cache

from pymorphy3 import MorphAnalyzer

from ah.russian_grammar.dictionary_search import indexed_candidates
from ah.russian_grammar.morphology import FEATURES, Morphology, from_tag
from ah.russian_grammar.parser import Occurrence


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
    def open_nominal(self) -> bool:
        return (
            self.source == "predicted"
            and self.pos == "NOUN"
            and not self.case
            and not self.correction
        )

    @property
    def opaque(self) -> bool:
        return "Fixd" in self.grammemes and "Abbr" in self.grammemes


def occurrences(text: str) -> tuple[Occurrence, ...]:
    from .segmentation import source_tokens

    tokens = source_tokens(text)
    end = len(tokens)
    while end and tokens[end - 1].surface in {".", "?", "!"}:
        end -= 1
    return tokens[:end]


@lru_cache(maxsize=8192)
def _readings(surface, corrections):
    engine = analyzer()
    surface = re.sub("[\\u0301\\u0341]", "", surface)
    variants = [(surface, None)]
    unknown = surface.isalpha() and not engine.word_is_known(surface)
    if (
        unknown
        and corrections
        and len(surface) > 2
        and re.search("[а-яёА-ЯЁ]", surface)
    ):
        variants.extend(
            (word, word)
            for word in indexed_candidates(
                engine, surface, max_distance=1, limit=float("inf")
            )
        )
    readings = []
    for spelling, correction in variants:
        parses = engine.parse(spelling)

        short = len(spelling) == 1 and spelling.islower()
        full = [
            p for p in parses if "Init" not in p.tag and not (short and "Abbr" in p.tag)
        ]
        for parsed in full or parses:
            if correction and not parsed.is_known:
                continue
            form = from_tag(parsed.tag)
            values = {feature: getattr(form, feature) for feature in FEATURES}
            if (
                not correction
                and not parsed.is_known
                and form.pos is None
                and spelling.isalpha()
            ):
                values["pos"] = "NOUN"
                values["person"] = "3per"
            if form.pos == "NOUN" or (
                form.pos == "NPRO" and form.case == "nomn" and not form.person
            ):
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
    if unknown and not any(f.open_nominal for f in readings):
        readings.append(
            Morph(
                lemma=surface.casefold(), pos="NOUN", person="3per", source="predicted"
            )
        )
    return tuple(dict.fromkeys(readings))


def lexical_readings(token: Occurrence) -> tuple[Morph, ...]:
    return _readings(token.surface, True)


def original_readings(token: Occurrence) -> tuple[Morph, ...]:
    return _readings(token.surface, False)


def discourse_form(token, domain):
    word = token.surface
    if not domain or word.isupper() or not re.fullmatch("[а-яёА-ЯЁ]+", word):
        return None
    if any(
        f.source == "dictionary"
        and f.grammemes & {"Name", "Surn", "Patr", "Geox", "Orgn", "Abbr", "Init"}
        for f in domain
    ):
        return None
    if any(f.pos == "NOUN" for f in domain):
        particle = next(
            (f for f in domain if f.pos == "PRCL" and not f.correction), None
        )
        if particle:
            return particle
    if not all(f.source == "predicted" and not f.correction for f in domain):
        return None
    short = re.sub(r"(.)\1+", r"\1", word.casefold())
    if not (len(word) == 2 and all(f.open_nominal for f in domain)) and not (
        short != word.casefold()
        and any(
            f.pos == "INTJ" and f.source == "dictionary"
            for f in _readings(short, False)
        )
    ):
        return None
    return Morph(
        pos="INTJ",
        lemma=word.casefold(),
        source="predicted",
        grammemes=frozenset({"INTJ"}),
    )
