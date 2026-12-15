from dataclasses import dataclass

from .compiler import Anchor, Attachment


@dataclass(frozen=True, slots=True)
class Expectation:
    token: int
    rule: str
    version: str
    closes_on: str
    direction: str = "RIGHT"
    blocks_frontier: bool = True


def object_of(choice, index):
    return isinstance(choice, Attachment) and choice.arc.head == index and choice.arc.label == "obj"


def pending(prefix, supports):
    for i, forms in enumerate(prefix.domains):
        heads = supports.get(("head", i), ())
        if heads == {Anchor.PENDING}:
            if any(f.pos == "PREP" for f in forms):
                yield Expectation(i, "preposition_government", "1", "case")
            elif any(f.pos == "PRCL" and f.lemma == "не" for f in forms):
                yield Expectation(i, "predicate_negation", "1", "neg")
            else:
                yield Expectation(i, "control", "1", "attachment")
        if forms and all(f.pos == "VERB" and f.transitivity == "tran" for f in forms):
            if not any(
                object_of(value, i) for j in range(len(prefix.domains)) for value in supports.get(("head", j), ())
            ):
                yield Expectation(i, "transitivity", "2", "obj", blocks_frontier=False)
