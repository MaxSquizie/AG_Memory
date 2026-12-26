import pytest

from ah.incremental.driver import Driver, Turn
from ah.incremental.groups import unit_members
from ah.incremental.ir_compiler import commit_frontier
from ah.incremental.morphology import occurrences
from ah.incremental.syntax import Forest
from tools.formalizer_v7_test_support import NativeSelector, native_fixture


class Answers:
    def __init__(self, *answers):
        self.answers = iter(answers)

    def select_probe(self, text, probe):
        answer = next(self.answers, "?")
        return answer if answer in {"?", "0"} else str(probe.options.index(answer) + 1)


def parse(text, *answers):
    return Driver(Answers(*answers)).process(text, Turn("s"))[-1]


@pytest.mark.parametrize(
    "text, relation, role",
    [
        ("Комната была светлой.", "cop", "SUBJECT"),
        ("Экспедиция была сложна.", "cop", "SUBJECT"),
        ("Посылка была отправлена.", "aux:pass", "OBJECT"),
    ],
)
def test_copula_preserves_actant(tmp_path, text, relation, role):
    step = parse(text)
    assert step.decision.admissible and not step.decision.probes
    assert (2, relation, 1) in {
        (a.head, a.label, a.dependent) for a in step.decision.reading.arcs
    }
    store, b, r = native_fixture(tmp_path / "copula")
    _, report = commit_frontier(step, text, store, b, r, NativeSelector())
    (uid,) = report.node_refs
    acts = store.ledger.data["nodes"][uid]["actants"]
    assert set(acts) == {role}
    assert (
        store._store.get_element_any_domain(acts[role]).properties["name"].value
        == text.split()[0]
    )


def test_predicate_agreement_before_probes():
    for text in ("Поля были зелёными.", "Ты будешь счастливой.", "Окна были чистыми."):
        d = parse(text).decision
        assert d.admissible and not d.probes
        assert [r.kind for r in d.regions] == ["property"]
    for text in (
        "Комната был светлой.",
        "Комната была светлым.",
        "Мы будет счастливыми.",
        "Я будешь счастливым.",
        "Будешь я счастливым.",
    ):
        step = parse(text)
        assert not step.decision.admissible and not step.decision.probes
        assert not step.syntax.count


def test_modifiers_and_designations_survive_projection():
    text = "Экспедиция была очень сложной."
    d = parse(text).decision
    assert not d.admissible and [p.slot for p in d.probes] == ["role"]
    assert parse(text, "DEGREE").decision.roles == ((2, "DEGREE"),)
    d = parse("Термин впервые появился в игре Doom.", "TIME", "LOCATION").decision
    assert d.admissible and set(unit_members(d.reading, 4)) == {4, 5}
    assert dict(d.roles) == {1: "TIME", 4: "LOCATION"}


def test_predicate_choice_does_not_invent_a_subject():
    text = "Живёт и работает в Таганроге."
    step = parse(text)
    assert step.syntax.count == 2
    assert step.decision.probes[0].slot == "structure"
    for host, option in zip((0, 2), step.decision.probes[0].options, strict=True):
        step = parse(text, option)
        d = step.decision
        assert not d.admissible and step.syntax.count == 1
        assert d.scope.operator == "AND" and d.scope.clauses == (0, 2)
        assert any(a.head == host and a.label == "obl" for a in d.reading.arcs)
        assert not any(a.label == "nsubj" for a in d.reading.arcs)
        assert d.probes[0].reduction == (2, 1)


def test_forms_and_arcs_share_one_support():
    f = Forest(occurrences("Письмо прочитает дитя"))
    subject = f.restrict(0, (2, "nsubj"))
    for fid in subject.supported_forms[2]:
        selected = subject.restrict_form(2, fid)
        assert selected.options[0] == [(2, "nsubj")]
        assert selected.options[2] == [(2, "obj")]
        assert selected.supported_forms[2] == {fid}
    with pytest.raises(ValueError, match="UNSUPPORTED_FORM"):
        subject.restrict_form(2, next(iter(subject.supported_forms[0])))


def test_morphology_only_after_tree_edges_are_fixed():
    text = "Первый выпуск Uncut вышел в мае 1997 года."
    step = parse(text)
    assert step.syntax.count == 2 and all(len(o) == 1 for o in step.syntax.options)
    (probe,) = step.decision.probes
    assert probe.slot == "morphology"
    assert not parse(text, "0").decision.admissible
    for option in probe.options:
        result = parse(text, option)
        assert result.syntax.count == 1
        assert result.syntax.options == step.syntax.options
        assert result.decision.probes[0].reduction == (2, 1)


def test_nominal_coordination_does_not_require_two_predicates():
    text = "Здание расписано сценами истории падения ангелов и войны в небесах."
    step = parse(text)
    assert step.decision.probes[0].slot == "structure"
    assert not step.decision.admissible


def test_incremental_copula_matches_fresh_tree_for_both_attachment_orders():
    for text in (
        "Комната была светлой",
        "Светлой была комната",
        "Была комната светлой",
    ):
        tokens = occurrences(text)
        tree = None
        for n in range(1, len(tokens) + 1):
            tree = Forest(tokens[:n], tree)
        fresh = Forest(tokens)
        assert tree.count == fresh.count == 1
        assert tree.options == fresh.options
        assert tree.supported_forms == fresh.supported_forms


def test_unmapped_selected_relation_blocks_instead_of_becoming_an_object():
    text = "Оркестром дирижировал César Mendoza Lasalle."

    class Select:
        def select_probe(self, text, probe):
            return (
                str(probe.options.index("xcomp") + 1)
                if "xcomp" in probe.options
                else "1"
            )

    step = Driver(Select()).process(text, Turn("s"))[-1]
    assert step.syntax.count == 1
    assert not step.decision.admissible
    (issue,) = step.decision.issues
    assert issue.code == "SCOPE_NOT_COVERED"
    assert (1, "xcomp", 0) in issue.grounds[1]
