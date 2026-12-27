import pytest

from ah.incremental.driver import Driver, Turn
from ah.incremental.groups import unit_members
from ah.incremental.ir_compiler import commit_frontier
from tools.formalizer_v7_test_support import NativeSelector, native_fixture


class Answers:
    def __init__(self, answers):
        self.answers = answers

    def select_probe(self, text, probe):
        answer = self.answers.get(probe.slot, "?")
        if isinstance(answer, int):
            return str(answer)
        return next(
            (str(i) for i, o in enumerate(probe.options, 1) if o.startswith(answer)),
            "?",
        )


def read(text, **answers):
    return Driver(Answers(answers)).process(text, Turn("s"))[-1]


def save(tmp_path, text, **answers):
    step = read(text, **answers)
    d = step.decision
    assert d.admissible, (d.issues, d.probes)
    store, b, r = native_fixture(tmp_path / "store")
    state, report = commit_frontier(step, text, store, b, r, NativeSelector())
    assert report.applied, state.diagnostics
    return d, [
        store.ledger.data["nodes"][uid]["actants"]
        for uid in report.node_refs
        if uid.startswith("N:")
    ]


def edges(d, label):
    return {(a.head, a.dependent) for a in d.reading.arcs if a.label == label}


@pytest.mark.parametrize(
    "text", ["Три ученика пришли.", "Три ученика пришло.", "3 ученика пришли."]
)
def test_outer_subject_internal_genitive(tmp_path, text):
    d, (act,) = save(tmp_path, text)
    assert not d.probes and "SUBJECT" in act
    assert d.reading.morphology[1].case == "gent"
    assert [(r.head, r.evidence) for r in d.regions if r.kind == "external_case"] == [
        (1, ("nomn", "gent"))
    ]


def test_two_counts_do_not_compete(tmp_path):
    d, (act,) = save(tmp_path, "Три ученика читали две книги.")
    assert not d.probes and set(act) == {"SUBJECT", "OBJECT"}
    assert [
        (r.head, r.evidence[0]) for r in d.regions if r.kind == "external_case"
    ] == [(1, "nomn"), (4, "accs")]


def test_compound_number(tmp_path):
    d, _ = save(tmp_path, "Двадцать один ученик пришёл.")
    assert unit_members(d.reading, 2) == (0, 1, 2)
    assert (
        next(r for r in d.regions if r.kind == "quantity").evidence[-1]
        == "двадцать один"
    )


@pytest.mark.parametrize(
    "text,head,adjectives",
    [
        ("Сестра купила хлеб и масло.", 2, set()),
        ("Сестра купила хлеб и свежее масло.", 2, {(5, 4)}),
        ("Сестра купила красные яблоки и спелые груши.", 3, {(3, 2), (6, 5)}),
    ],
)
def test_member_extents(tmp_path, text, head, adjectives):
    d, (act,) = save(tmp_path, text, group="One group")
    assert set(act) == {"SUBJECT", "OBJECT"}
    assert [p.slot for p in d.probes] == ["group"]
    assert edges(d, "amod") == adjectives
    assert unit_members(d.reading, head) == tuple(range(2, len(text.split())))


@pytest.mark.parametrize(
    "text,answer,link,host,child",
    [
        ("Мой брат, инженер, приехал.", "Apposition", "appos", 1, 3),
        ("Ученик, очень довольный, вернулся.", "Detached attribute", "amod", 0, 3),
        ("В городе, в центре, стоял дом.", "Clarification", "clarification", 1, 4),
    ],
)
def test_insert_is_part_of_mention(tmp_path, text, answer, link, host, child):
    d, (act,) = save(tmp_path, text, group=answer, role="LOCATION")
    assert (host, child) in edges(d, link)
    assert child in unit_members(d.reading, host)
    assert "OBJECT" not in act and not edges(d, "parataxis")


def test_designation_and_subject(tmp_path):
    d, _ = save(
        tmp_path,
        "Город подчиняется административному округу Нижняя Бавария.",
        voice="Non-passive",
        role="RECIPIENT",
    )
    assert edges(d, "nsubj") == {(1, 0)}
    assert edges(d, "appos") == {(3, 5)}
    assert edges(d, "amod") == {(3, 2), (5, 4)}
    p = read("Подчиняется административному округу Нижняя Бавария.").decision.probes[0]
    assert p.slot == "attachment" and len(p.options) == 2


@pytest.mark.parametrize("answer,host", [("учителя", 2), ("ученика", 3)])
def test_postpositive_adjective(tmp_path, answer, host):
    d, _ = save(
        tmp_path,
        "Брат встретил учителя ученика нового.",
        morphology="lemma=новый",
        group=answer,
    )
    assert edges(d, "amod") == {(host, 4)}


def test_incompatible_attribute():
    d = read("Ученица, довольный, вернулась.").decision
    assert not d.admissible
    assert all("Detached attribute" not in p.options for p in d.probes)


def test_auxiliary_and_local_objects(tmp_path):
    d, (first, second) = save(tmp_path, "Иван будет читать книгу и писать письмо.")
    assert first["SUBJECT"] == second["SUBJECT"] and first["OBJECT"] != second["OBJECT"]
    assert edges(d, "aux") == {(2, 1), (5, 1)}
    assert all(d.reading.morphology[j].tense == "futr" for j in (2, 5))


def test_subject_and_object_independent(tmp_path):
    d, (first, second) = save(tmp_path, "Иван бежал и читал книгу.", morphology="impf")
    assert first["SUBJECT"] == second["SUBJECT"]
    assert "OBJECT" not in first and "OBJECT" in second
    assert all(p.slot != "shared" for p in d.probes)


@pytest.mark.parametrize("answer,count", [(1, 2), (2, 1)])
def test_modifier_scope(tmp_path, answer, count):
    d, acts = save(
        tmp_path, "Иван читает и пишет в школе.", modifier_scope=answer, role="LOCATION"
    )
    assert sum("LOCATION" in a for a in acts) == count
    assert len({a["LOCATION"] for a in acts if "LOCATION" in a}) == 1
    assert sum(p.slot == "role" for p in d.probes) == 1


@pytest.mark.parametrize("answer,count,wide", [(1, 1, None), (2, 2, None), (3, 0, 1)])
def test_negative_scope(tmp_path, answer, count, wide):
    d, _ = save(
        tmp_path, "Иван не читал и обсуждал книгу.", shared=1, negation_scope=answer
    )
    assert len(edges(d, "neg")) == count and d.scope.negation == wide
    assert edges(d, "obj") == {(2, 5), (4, 5)}


@pytest.mark.parametrize(
    "text",
    [
        "Брат и сестра пришёл.",
        "Два девочки пришли.",
        "Иван купил книгу и Мария — ручка.",
        "Иван читал и ушла.",
        "Иван быстро читает и пишет.",
    ],
)
def test_no_guess(text):
    assert not read(text).decision.admissible


def test_distinct_actors_can_share_object(tmp_path):
    d, (first, second) = save(tmp_path, "Иван написал и Пётр проверил отчёт.", shared=1)
    assert first["SUBJECT"] != second["SUBJECT"]
    assert first["OBJECT"] == second["OBJECT"]
    assert edges(d, "obj") == {(1, 5), (4, 5)}


def test_series_of_counts(tmp_path):
    d, _ = save(tmp_path, "Три ученика и пять учителей пришли.", group=1)
    assert [r.members for r in d.regions if r.kind == "quantity"] == [(0, 1), (3, 4)]
    assert edges(d, "nummod") == {(1, 0), (4, 3)}


def test_count_limit_does_not_fall_through(monkeypatch):
    from ah.incremental import nominal_projection
    from ah.russian_grammar.parser import AnalysisBudgetExceeded

    def stopped(*args):
        raise AnalysisBudgetExceeded("QUANTITY_BUDGET")

    monkeypatch.setattr(nominal_projection, "quantity_groups", stopped)
    d = read("Три ученика пришли.").decision
    assert not d.admissible and not d.probes and d.issues[0].code == "COMPUTATION_LIMIT"


@pytest.mark.parametrize("pick,actors", [(1, {(1, 0), (3, 0)}), (2, {(1, 0), (3, 4)})])
def test_subject_choice_is_supported(pick, actors):
    d = read(
        "Мама читает и пишет письмо.", subject_distribution=pick, shared=2
    ).decision
    assert d.admissible and edges(d, "nsubj") == actors
