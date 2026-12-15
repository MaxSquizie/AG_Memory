from ah.incremental.driver import Driver, Turn
from ah.incremental.groups import ranges
from ah.incremental.morphology import occurrences


class Choices:
    def __init__(self, **rules):
        self.rules = rules

    def select_probe(self, text, probe):
        return self.rules.get(probe.slot, "?")


def test_enclosed_boundaries_and_discontinuous_addresses():
    for opening, closing in (("«", "»"), ("(", ")"), ('"', '"')):
        text = f"{opening}Студент работает. Врач спит.{closing} Иван читает."
        steps = Driver().process(text, Turn("s"))
        assert len([s for s in steps if s.boundary]) == 1
        assert not steps[-1].decision.admissible
    tokens = occurrences("a b c d")
    assert ranges(tokens, (0, 2, 3)) == ((0, 1), (4, 7))


def test_address_requires_confirmation_and_cannot_supply_subject():
    text = "Мама, я работаю."
    for answer in ("0", "?", "2", "1"):
        d = Driver(Choices(detached=answer)).process(text, Turn("s"))[-1].decision
        assert d.admissible == (answer == "1")
        if d.admissible:
            assert {a.label: a.dependent for a in d.reading.arcs} == {"vocative": 0, "punct": 1, "nsubj": 2}
