from .grammar import small_count, numeral_pair
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import product

from ah.russian_grammar.morphology import CASE_EQUIVALENTS
from ah.russian_grammar.parser import Occurrence
from ah.russian_grammar.prepositions import GOVERNMENT
from ah.russian_grammar.rules import attribute_agrees, prepositional_form, subject_agrees

from .morphology import Morph, lexical_readings, original_readings


NOMINAL = frozenset({"NOUN", "NPRO"})
PROPER_NAME = frozenset({"Name", "Surn", "Patr"})
PP_CASES = frozenset().union(*GOVERNMENT.values())


@dataclass(frozen=True, slots=True)
class Arc:
    head: int
    dependent: int
    label: str
    head_reading: Morph
    dependent_reading: Morph
    rule: str


def finite(reading: Morph) -> bool:
    return reading.pos == "VERB" and reading.mood == "indc"


def counted_form(noun, numeral):
    if numeral.pos=="NUMR":
        if numeral.case not in {"nomn","accs"}:
            return noun.case==numeral.case and noun.number=="plur"
        if numeral.gender and noun.gender and numeral.gender!=noun.gender and not (numeral.gender=="masc" and noun.gender=="neut"):
            return False
        return noun.case=="gent" and noun.number==("sing" if small_count(numeral) else "plur")
    if not numeral.lemma.isdecimal() or "NUMB" not in numeral.grammemes:
        return False
    last = int(numeral.lemma[-2:])
    units = last % 10 if not 11 <= last <= 14 else 0
    if units == 1:
        return noun.number == "sing" and noun.case == "accs"
    return noun.case == "gent" and noun.number == ("sing" if 2 <= units <= 4 else "plur")


def relations(head: Morph, dependent: Morph):
    if finite(head):
        if dependent.pos == "PRCL" and dependent.lemma == "не":
            yield "neg", "predicate_negation"
        if dependent.pos == "COMP":
            yield "advmod", "comparative_adverb"
        if dependent.pos == "ADVB":
            yield "advmod", "adverbial"
        if dependent.pos in NOMINAL:
            if dependent.open_nominal:
                if head.person in {None, "3per"} and "Impe" not in head.grammemes:
                    yield "nsubj", "open_nominal_subject"
                if head.transitivity == "tran":
                    yield "obj", "open_nominal_object"
            if dependent.case == "nomn" and "Impe" not in head.grammemes and subject_agrees(dependent, head):
                yield "nsubj", "subject_agreement"
            if dependent.case in {"accs", "acc2"} and head.transitivity == "tran":
                yield "obj", "direct_object"
            if dependent.case in {"datv", "ablt"} and "Af-p" not in dependent.grammemes:
                yield "obl", "oblique_case"
            if dependent.case in PP_CASES:
                yield "obl", "pp"
    if head.pos == "NOUN" and counted_form(head, dependent):
        yield "nummod", "numeral_agreement"
    if head.pos=="NUMR" and dependent.pos=="NUMR" and head.case==dependent.case and numeral_pair(dependent, head):
        yield "compound","numeral_part"
    if head.pos==dependent.pos=="NOUN" and head.case==dependent.case and head.number==dependent.number and head.grammemes & PROPER_NAME and dependent.grammemes & PROPER_NAME and not head.grammemes.intersection(dependent.grammemes,PROPER_NAME):
        yield "flat","proper_name"
    if head.pos in NOMINAL:
        if dependent.pos == "ADJF" and attribute_agrees(dependent, head):
            yield "amod", "attribute_agreement"
        elif (
            dependent.pos == "ADJF"
            and head.pos == "NOUN"
            and {"Fixd", "Apro"} <= dependent.grammemes
            and head.case in dependent.grammemes
            and head.number in dependent.grammemes
            and (head.number == "plur" or head.gender in dependent.grammemes)
        ):
            yield "amod", "fixed_possessive"
        if dependent.pos in NOMINAL:
            if (head.pos == "NOUN" and head.grammemes.isdisjoint(PROPER_NAME)
                    and dependent.case in {"gent", "gen2"}):
                yield "nmod", "genitive"
            if dependent.case in PP_CASES:
                yield "nmod", "pp"
        if dependent.pos == "PREP":
            cases = GOVERNMENT.get(dependent.lemma, ())
            if (head.case in cases or CASE_EQUIVALENTS.get(head.case) in cases) and prepositional_form(
                dependent.lemma, head.pos, head.case, head.number, head.animacy, head.person, head.grammemes,
            ):
                yield "case", "preposition_government"


def evaluate_pair(left: int, right: int, left_readings: tuple[Morph, ...],
                  right_readings: tuple[Morph, ...]) -> tuple[Arc, ...]:
    return tuple(
        Arc(head, dependent, label, head_form, dependent_form, rule)
        for head, dependent, heads, dependents in (
            (left, right, left_readings, right_readings),
            (right, left, right_readings, left_readings),
        )
        for head_form, dependent_form in product(heads, dependents)
        for label, rule in relations(head_form, dependent_form)
        if label != "nummod" or dependent < head
        if label != "compound" or dependent + 1 == head
        if label != "flat" or dependent == head + 1
        if (label != "neg" or dependent + 1 == head)
        if (label != "case" or dependent < head) and (rule != "genitive" or head < dependent)
    )


class PrefixPairs:
    def __init__(self) -> None:
        self._tokens: list[Occurrence] = []
        self._domains: list[tuple[Morph, ...]] = []
        self._versions: list[int] = []
        self._pairs: dict[tuple[int, int], tuple[Arc, ...]] = {}
        self._predications = {}
        self.centre_solver = None
        self.governed_links = []
        self.centre_proofs = None
        self.group_prefixes = {}
        self.group_proofs = {}
        self.group_links = ()
        self.analytic_pairs = {}
        self.relative_projection = None
        self._trial = None
        self.witnesses = set()
        self.position_networks = {}
        self.position_charts = {}
        self.position_forests = {}
        self.position_sources = {}
        self.pair_checks = 0
        self.reading_checks = 0

    @property
    def tokens(self) -> tuple[Occurrence, ...]:
        return tuple(self._tokens)

    @property
    def domains(self) -> tuple[tuple[Morph, ...], ...]:
        return tuple(self._domains)

    @property
    def versions(self) -> tuple[int, ...]:
        return tuple(self._versions)

    @property
    def arcs(self) -> tuple[Arc, ...]:
        return tuple(arc for pair in self._pairs.values() for arc in pair)

    @property
    def predications(self):
        return tuple(a for row in self._predications.values() for a in row)

    def append(self, token: Occurrence, readings: Iterable[Morph] | None = None, *, evaluate=True) -> int:
        if token.start < 0 or not token.surface or token.end - token.start != len(token.surface):
            raise ValueError("Invalid source occurrence")
        if self._tokens and token.start < self._tokens[-1].end:
            raise ValueError("Source occurrences must arrive in increasing order")
        domain = original_readings(token) if readings is None else tuple(dict.fromkeys(readings))
        index = len(self._tokens)
        if evaluate:
            self._update(index, domain)
        self.centre_proofs = None
        self.group_prefixes = {
            k: v for k, v in self.group_prefixes.items() if v[0] == index
        }
        self.group_proofs = {}
        self.group_links = ()
        self._tokens.append(token)
        self._domains.append(domain)
        self._versions.append(0)
        return index

    def branch_with_edits(self, edits):
        trial = self._trial
        if trial is None:
            trial = PrefixPairs()
        for index in range(len(trial._tokens), len(self._tokens)):
            forms = (*self._domains[index], *edits.get(index, ()))
            # Reuse the original pairs except where a domain has grown.
            trial.append(self._tokens[index], forms, evaluate=False)
            for other in range(index):
                if index not in edits and other not in edits:
                    trial._pairs[other, index] = self._pairs[other, index]
                    trial._predications[other, index] = self._predications[other, index]
                else:
                    from .centres import pair_links

                    trial._predications[other, index] = tuple(
                        pair_links(other, index, trial._domains[other], forms)
                    )
                    trial._pairs[other, index] = trial._check_pair(
                        other, index, trial._domains[other], forms
                    )
        self._trial = trial
        return trial

    def expand_spelling(self, supports=None, *, review=None) -> bool:
        changed = False
        # A possible reference postpones the local retry. It cannot repair
        # a syntactically impossible clause or suppress normal end recovery.
        if review and review.alternatives:
            for index, alternatives in review.alternatives:
                self.replace_readings(index, (*self._domains[index], *alternatives))
            return True
        for i, (token, domain) in enumerate(zip(self.tokens, self.domains, strict=True)):
            if not any(f.open_nominal for f in domain) or any(f.correction for f in domain):
                continue
            if supports is not None and len(supports.get(("morph", i), ())) < 2:
                continue
            corrections = tuple(f for f in lexical_readings(token) if f.correction)
            if corrections:
                self.replace_readings(i, (*domain, *corrections))
                changed = True
        return changed

    def replace_readings(self, index: int, readings: Iterable[Morph]) -> None:
        if not 0 <= index < len(self._tokens):
            raise IndexError(index)
        domain = tuple(dict.fromkeys(readings))
        if frozenset(domain) == frozenset(self._domains[index]):
            return
        self._update(index, domain)
        self._domains[index] = domain
        self._versions[index] += 1
        self.governed_links = []
        self.centre_proofs = None
        self.group_prefixes = {}
        self.group_proofs = {}
        self.group_links = ()
        self.position_networks.clear()
        self.position_charts.clear()
        self.position_forests.clear()
        self.position_sources.clear()
        self._trial = None
        self.witnesses.clear()
        self.analytic_pairs = {
            k: v for k, v in self.analytic_pairs.items()
            if index not in (k[0], k[1], k[2].auxiliary)
        }

    @staticmethod
    def _check_pair(left, right, first, second):
        from .costs import charge
        charge("structure")
        charge("features", 2 * len(first) * len(second))
        return evaluate_pair(left, right, first, second)

    def _update(self, index: int, domain: tuple[Morph, ...]) -> None:
        updated = {}
        checks = 0
        for other, existing in enumerate(self._domains):
            if other == index:
                continue
            left, right, first, second = (
                (other, index, existing, domain) if other < index else (index, other, domain, existing)
            )
            updated[left, right] = self._check_pair(left, right, first, second)
            checks += 2 * len(first) * len(second)
        from .centres import pair_links

        for left, right in updated:
            first = domain if left == index else self._domains[left]
            second = domain if right == index else self._domains[right]
            self._predications[left, right] = tuple(
                pair_links(left, right, first, second)
            )
        self._pairs.update(updated)
        self.pair_checks += len(updated)
        self.reading_checks += checks
