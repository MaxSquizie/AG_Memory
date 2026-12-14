from dataclasses import dataclass, replace
from functools import cache
from hashlib import sha256
from importlib.resources import files

from ah.russian_grammar.valency import _required

from .compiler import Anchor, Attachment


@dataclass(frozen=True, slots=True)
class Expectation:
    token: int
    rule: str
    version: str
    closes_on: str
    direction: str = "RIGHT"
    blocks_frontier: bool = True


@cache
def requirements():
    data = files("ah.russian_grammar").joinpath("lexicon/required_arguments.tsv").read_bytes()
    groups = _required()
    keys = frozenset((lemma, pos) for lemma in ("класть", "положить") for pos in ("VERB", "INFN"))
    if any(groups.get(key) != [frozenset({"object"})] for key in keys):
        raise ValueError("SLOT_UNDECIDED")
    return keys, sha256(data).hexdigest()


def object_of(choice, index):
    return isinstance(choice, Attachment) and choice.arc.head == index and choice.arc.label == "obj"


@dataclass(frozen=True, slots=True)
class RequiredObject:
    scope: tuple
    keys: frozenset
    version: str

    @property
    def immutable_key(self):
        return self.keys, self.version

    def supports(self, domains):
        predicate, *dependents = self.scope
        return any((form.lemma, form.pos) not in self.keys for form in domains[predicate]) or any(
            object_of(value, predicate[1]) for key in dependents for value in domains[key]
        )


def constrain(compiled, keys, version):
    factors = list(compiled.factors)
    for i in range(len(compiled.versions)):
        predicate = "morph", i
        if any((form.lemma, form.pos) in keys for form in compiled.domains[predicate]):
            targets = tuple(key for key, values in compiled.domains.items()
                            if key[0] == "head" and any(object_of(value, i) for value in values))
            factors.append(RequiredObject((predicate, *targets), keys, version))
    return replace(compiled, factors=tuple(factors))


def pending(prefix, supports, keys, version):
    for i, forms in enumerate(prefix.domains):
        heads = supports.get(("head", i), ())
        if heads == {Anchor.PENDING}:
            if any(f.pos == "PREP" for f in forms):
                yield Expectation(i, "preposition_government", "1", "case")
            elif any(f.pos == "PRCL" and f.lemma == "не" for f in forms):
                yield Expectation(i, "predicate_negation", "1", "neg")
            else:
                yield Expectation(i, "control", "1", "attachment")
        if forms and all((f.lemma, f.pos) in keys for f in forms):
            if not any(object_of(value, i) for j in range(len(prefix.domains))
                       for value in supports.get(("head", j), ())):
                yield Expectation(i, "required_arguments", version, "obj")
