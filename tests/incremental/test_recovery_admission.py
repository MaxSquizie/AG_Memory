import pytest
import test_session
from test_parallel import Pick

from ah.incremental import ellipsis
from ah.incremental.driver import Turn
from ah.russian_grammar.parser import AnalysisBudgetExceeded

memory_session = test_session.session


@pytest.mark.parametrize("failure", [None, "dependency", "budget"])
@pytest.mark.parametrize(
    "text,previous",
    [
        ("Иван купил книгу, а Мария — ручку.", False),
        ("Иван и Мария читали книгу.", False),
        ("Иван купил книгу. А Мария — ручку.", True),
    ],
)
def test_one_admission_before_storage(
    memory_session, monkeypatch, text, previous, failure
):
    reopen, actors = memory_session
    driver = reopen()
    driver.selector = Pick({"group": "2", "ellipsis": "1"})

    def facts():
        return {
            u for u in reopen().memory.store.ledger.f_visible() if u.startswith("N:")
        }

    before = set()
    checks = []
    validate = ellipsis.validate_recovery

    def check(decision, *args):
        before.update(facts())
        checks.append(decision.recovery.previous_clause)
        assert not decision.recovery.conditional
        return validate(decision, *args)

    def unsupported(*args):
        if failure == "budget":
            raise AnalysisBudgetExceeded("admission")
        return False

    monkeypatch.setattr(ellipsis, "validate_recovery", check)
    if failure:
        monkeypatch.setattr(ellipsis, "supports_dependency", unsupported)
    d = driver.process(
        text,
        Turn("b", *actors, function="ASSERTION"),
    )[-1].decision
    assert checks == [previous], (d.issues, d.probes, d.reading, before)
    if failure:
        assert d.recovery_rejected and not d.admissible and d.recovery is None
        assert any(i.code == "COMPUTATION_LIMIT" for i in d.issues) == (
            failure == "budget"
        )
        assert facts() == before
    else:
        assert d.admissible and d.recovery and not d.recovery_rejected
        assert facts() > before


def test_same_transfer_questions_across_clause_boundaries():
    from test_positions import Select

    from ah.incremental.driver import Driver

    questions = []
    for separator in (", а", ". А"):
        text = f"Иван подарил брату книгу{separator} Мария — ручку."
        driver = Driver(Select("1", "RECIPIENT"))
        d = driver.process(text, Turn("s"))[-1].decision
        assert d.admissible and not d.recovery.conditional
        probes = [p for p in d.probes if p.slot == "ellipsis"]
        assert len(probes) == 2
        assert all("Мария" in text[slice(*p.span)] for p in probes)
        questions.append([p.options for p in probes])
    assert questions[0] == questions[1]
    assert questions[0][0] != questions[0][1]


def test_supplied_previous_turn_uses_same_admission():
    from ah.incremental.driver import Driver

    driver = Driver(Pick({"ellipsis": "1"}))
    driver.process("Иван купил книгу.", Turn("a"))
    d = driver.process("А Мария — ручку.", Turn("b", reply_to="a"))[-1].decision
    assert d.admissible and d.recovery.previous_clause
    assert d.recovery.antecedent[0] == "a"
    assert {source for source, _, _ in d.recovery.fragments} == {"a", "b"}
