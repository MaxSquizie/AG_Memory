from dataclasses import dataclass

from ah.russian_grammar.lexical_parts import attested, opaque_abbreviation
from ah.russian_grammar.morphology import FEATURES, Morphology, from_tag
from ah.russian_grammar.parser import Occurrence
from ah.russian_grammar.prepositions import FORMS, TOKEN
from ah.russian_grammar.probe import MAX_WORD_CHOICES
from ah.russian_grammar.recovery import spelling_sites
from ah.russian_grammar.rules import dictionary, known_forms, unaccented


@dataclass(frozen=True, kw_only=True)
class Morph(Morphology):
    lemma: str
    grammemes: frozenset[str] = frozenset()
    source: str = "fixture"
    correction: str | None = None

    @property
    def opaque(self) -> bool:
        return self.source == "capitalization"


def occurrences(text: str) -> tuple[Occurrence, ...]:
    tokens = tuple(Occurrence(match[0], match.start(), match.end()) for match in TOKEN.finditer(text))
    end = len(tokens)
    while end and tokens[end - 1].surface in {".", "?", "!"}:
        end -= 1
    return tokens[:end]


def _readings(surface: str, correction: str | None = None):
    known = known_forms(surface)
    direct = set(attested(surface))
    spelling = unaccented(surface).casefold()
    forms = []
    for lemma, tag in known:
        if (lemma, tag) in direct:
            source = "dictionary"
        elif lemma == surface and opaque_abbreviation(surface):
            source = "capitalization"
        else:
            source = "lexicon"
        forms.append((lemma, tag, source))
    if not known:
        forms.extend((parse.normal_form, parse.tag, "predicted")
                     for parse in dictionary().parse(surface) if not parse.is_known)
    if spelling in FORMS and not any(tag.POS == "PREP" for _, tag, _ in forms):
        forms.append((FORMS[spelling], dictionary().TagClass("PREP"), "lexicon"))
    for lemma, tag, source in forms:
        form = from_tag(tag)
        values = {feature: getattr(form, feature) for feature in FEATURES}
        if form.pos == "NOUN" or (form.pos == "NPRO" and form.case == "nomn" and not form.person):
            values["person"] = "3per"
        if form.pos == "PREP":
            lemma = FORMS.get(spelling, lemma)
        yield Morph(lemma=lemma, grammemes=frozenset(map(str, tag.grammemes)), source=source,
                    correction=correction, **values)


def lexical_readings(token: Occurrence) -> tuple[Morph, ...]:
    corrections = next((options for _, options in spelling_sites(
        (token,), budget=128, limit=MAX_WORD_CHOICES - 1
    )), ())
    readings = list(_readings(token.surface))
    for correction in corrections:
        readings.extend(_readings(correction, correction))
    return tuple(dict.fromkeys(readings))
