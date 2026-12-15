from dataclasses import replace
from unittest.mock import Mock

import pytest

from ah.incremental.diagnostics import CODES, issue
from ah.incremental.driver import Driver, Turn


def test_completion_is_reversible_until_boundary_and_attachment_requires_evidence():
    text = "Иван положил книгу на стол"
    driver = Driver()
    steps = driver.process(text, Turn("s"))
    assert [s.decision.complete for s in steps] == [False, True, True, False, True, True]
    assert all(s.decision.continuable and not s.decision.admissible for s in steps)
    assert [tuple(e.closes_on for e in s.decision.expectations) for s in steps[:4]] == [
        ("attachment",), ("obj",), (), ("case",)]
    assert steps[-1].decision.issues[0].code == "AMBIGUOUS"
    for index in (1, 3):
        prefix = text[:steps[index].tokens[-1].end]
        terminal = driver.process(prefix, Turn(str(index)))[-1].decision
        assert not terminal.admissible
        if index==3:
            assert terminal.issues[0].subcode=="END_OF_TEXT"
            assert steps[index].decision.issues[0].subcode=="PENDING_CONTROL"
        else:
            assert terminal.issues[0].subcode=="SLOT_UNDECIDED"
            assert not steps[index].decision.admissible
    alternatives = set()
    for response, code in (("1", None), ("2", None), ("?", "AMBIGUOUS"), ("0", "NO_ALTERNATIVE"),
                           ("1.", "PROBE_NO_ANSWER")):
        selector = Mock()
        selector.select.return_value = response
        driver = Driver(selector)
        result = driver.process(text, Turn("s"))[-1].decision
        assert driver.process(text, Turn("s"))[-1].decision is result
        assert selector.select.call_count == (2 if response in {"1.","1"} else 1)
        if code:
            assert not result.admissible and code in (result.issues[0].code, result.issues[0].subcode)
        else:
            assert result.admissible
            alternatives.add(next(a.head for a in result.reading.arcs if a.rule == "pp"))
    assert alternatives == {1, 2}


def test_questions_require_address_participants_and_scope_and_keep_all_answers():
    driver = Driver()
    for i, verb in enumerate(("читал", "купил")):
        question = driver.process(f"Что ты {verb}?", Turn(str(i), "a", "b"))[-1].decision
        assert question.query and not question.query.blocks_frontier and not question.admissible
    turn = Turn("r", "b", "a", reply_to="0")
    for candidate in (Turn("no", "b", "a"), replace(turn, source="other", scope="other"),
                      replace(turn, source="stranger", speaker="x")):
        assert not driver.process("Книгу.", candidate)[-1].decision.admissible
    assert driver.process("Иван пришёл.", replace(turn, source="clause"))[-1].decision.answer is None
    assert all(q.state == "OPEN" for q in driver.questions.values())
    for i in ("first", "second"):
        assert driver.process("Книгу.", replace(turn, source=i))[-1].decision.admissible
    first, second = driver.questions.values()
    assert first.state == "ANSWERED" and len(first.answers) == 2 and second.state == "OPEN"
    with pytest.raises(ValueError):
        driver.process("Фильм.", replace(turn, source="first"))


def test_boundary_preserves_negation_and_never_licenses_missing_frame():
    steps = Driver().process("Иван спит. Иван не пришёл", Turn("s"))
    positive, negative = [s.decision for s in steps if s.boundary]
    assert positive.admissible and negative.admissible
    assert negative.source[1] > positive.source[2]
    assert [a.label for a in negative.reading.arcs].count("neg") == 1
    for response, code in (("2","SCOPE_NOT_COVERED"), ("?","AMBIGUOUS"), ("0","NO_ALTERNATIVE")):
        selector = Mock()
        selector.select.return_value = response
        result = Driver(selector).process("Иван положил.", Turn("s"))[-1].decision
        assert not result.admissible and code in (result.issues[0].code,result.issues[0].subcode)
    assert not Driver().process("Иван положил.", Turn("s"))[-1].decision.admissible
    for parent, children in CODES.items():
        for name in children or {parent}:
            diagnostic = issue(name, ("s", 0, 1), "rule")
            assert diagnostic.code == parent
            assert diagnostic.blocks_frontier == (name not in {"NO_ANTECEDENT", "ANIMACY_MISMATCH"})
