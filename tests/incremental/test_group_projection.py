import pytest

from ah.incremental.driver import Driver, Turn
from ah.incremental.ir_compiler import FrontierGrammar, commit_frontier
from tools.formalizer_v7_test_support import NativeSelector, native_fixture


class Select:
    def __init__(self, *choices):
        self.choices = choices

    def select_probe(self, text, probe):
        for i, option in enumerate(probe.options, 1):
            if option in self.choices or option.split(" [")[0] in self.choices:
                return str(i)
        return "?"


def save(tmp_path, text, *choices):
    step = Driver(Select(*choices)).process(text, Turn("s"))[-1]
    assert step.decision.admissible
    store, binding, release = native_fixture(tmp_path / "store")
    _, report = commit_frontier(step, text, store, binding, release, NativeSelector())
    assert report.applied
    acts = [
        store.ledger.data["nodes"][uid]["actants"]
        for uid in report.node_refs
        if uid.startswith("N:")
    ]
    return step, acts, store


@pytest.mark.parametrize(
    "text, role",
    [
        ("Посылка была отправлена и получена.", "OBJECT"),
        ("Письмо написано и отправлено.", "OBJECT"),
        ("Река широка и глубока.", "SUBJECT"),
    ],
)
def test_shared_subject(tmp_path, text, role):
    step, (first, second), _ = save(tmp_path, text)
    assert not step.decision.probes
    assert first[role] == second[role]


def test_independent_subjects(tmp_path):
    _, (first, second), _ = save(tmp_path, "Счёт оплачен и посылка отправлена.")
    assert first["OBJECT"] != second["OBJECT"]


def test_shared_subject_requires_agreement():
    step = Driver().process("Письмо написано и отправлена.", Turn("s"))[-1]
    assert not step.decision.admissible


def test_embedded_degree(tmp_path):
    text = "Роман был принят и напечатан в рекордно короткие сроки."
    step, (first, second), _ = save(
        tmp_path, text, "aux:pass", "напечатан", "nsubj:pass", "inan", "TIME"
    )
    assert first["OBJECT"] == second["OBJECT"]
    assert any(
        a.rule == "attribute_degree" and a.dependent == 6 and a.head == 7
        for a in step.decision.reading.arcs
    )
    assert sum("TIME" in x for x in (first, second)) == 1


@pytest.mark.parametrize("dash", ["—", "–", "--"])
def test_nominal_groups(tmp_path, dash):
    text = f"Обложка книги {dash} рисунок автора."
    step, (acts,), store = save(tmp_path, text, "Nominal assertion")
    assert set(acts) == {"SUBJECT"}
    assert (
        store._store.get_element_any_domain(acts["SUBJECT"]).properties["name"].value
        == "Обложка книги"
    )
    assert list(FrontierGrammar(step).evidence()["phrase_keys"].values()) == [
        "рисунок автор"
    ]
    if dash == "–":
        assert not step.decision.probes
        return
    before, after = step.decision.probes[0].reduction
    assert before > after > 0


@pytest.mark.parametrize("answer", ["?", "Single noun phrase or fragment"])
def test_fragment_not_asserted(answer):
    step = Driver(Select(answer)).process("Округ коммуны -- Тюль.", Turn("s"))[-1]
    assert not step.decision.admissible
    assert [p.slot for p in step.decision.probes] == ["predication"]


def test_second_locative_with_separate_passive_subjects(tmp_path):
    text = "В 1994 году были проведены раскопки и обнаружен фундамент храма."
    step, (first, second), _ = save(
        tmp_path,
        text,
        "nummod",
        "dependency=case, governing_word=году",
        "dependency=aux:pass, governing_word=проведены",
        "dependency=obl, governing_word=проведены",
        "TIME",
    )
    assert step.decision.reading.morphology[2].case == "loc2"
    assert first["OBJECT"] != second["OBJECT"]
    assert any("TIME" in x for x in (first, second))
