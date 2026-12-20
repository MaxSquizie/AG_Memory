# -*- coding: utf-8 -*-
"""P02.6 — Отзыв знаний.

Контракт: отзыв отдельного основания утверждения; при потере последнего
действующего основания утверждение и зависимые от него выводы исключаются из
доступных фактов; история изменений сохраняется и переживает перезагрузку.
"""
from ah.formalizer.write_permissions import _FORMALIZATION, _REVISION
import pytest

from ah.formalizer.canonical_ledger import digest
from ah.formalizer.store_interface import StoreOp, TerminalOutcome
from tools.formalizer_v7_test_support import journal_plan

from tests.incremental.test_knowledge_write import open_store, plan, submit


def _add_dependent(store, conclusion, premise_support, *, rule="MODUS_PONENS", goal_run="run:dep"):
    """Create a derived conclusion that rests on an existing root support."""
    ops = (
        StoreOp("ENSURE_FUNCTION", dict(uid=conclusion, function_id="POSSIBLE",
                                        operands=["negation"], content_key=digest({"predicate": conclusion})), ("F1",)),
        StoreOp("ADD_DERIVED_SUPPORT", dict(record_id=conclusion + ":proof", conclusion_ref=conclusion,
                                            kind="DERIVED", rule_id=rule, goal_run_id=goal_run,
                                            premise_support_refs=[premise_support]), ("F1",)),
    )
    decision = journal_plan(store, ops, run_id="run:" + conclusion, observation_id=conclusion,
                            version=1, batch_hash="batch:" + conclusion)
    return store.commit_transaction(ops, decision.marker, decision, writer=_FORMALIZATION)


def test_retract_one_of_two_independent_grounds_keeps_fact(tmp_path):
    store = open_store(tmp_path / "ledger")
    assert submit(store, "one").outcome == TerminalOutcome.APPLIED
    assert submit(store, "two").outcome == TerminalOutcome.APPLIED
    core = store._core
    assert core.read_fact("negation").eligible_support_ids == ("proof:one", "proof:two")
    # Отзыв одного основания не убивает утверждение: второе остаётся действительным.
    assert store.retract("proof:one", writer=_REVISION) is True
    fact = core.read_fact("negation")
    assert fact is not None
    assert fact.eligible_support_ids == ("proof:two",)
    assert [row["type"] for row in fact.history] == [
        "CREATED", "SUPPORT_ADDED", "SUPPORT_ADDED", "SUPPORT_RETRACTED"]


def test_last_ground_excludes_assertion_and_dependent_conclusions(tmp_path):
    path = tmp_path / "ledger"
    store = open_store(path)
    assert submit(store, "one").outcome == TerminalOutcome.APPLIED
    assert submit(store, "two").outcome == TerminalOutcome.APPLIED
    core = store._core
    # Зависимый вывод, стоящий на первом основании.
    assert _add_dependent(store, "derived", "proof:one").outcome == TerminalOutcome.APPLIED
    assert core.read_fact("negation") is not None
    assert core.read_fact("derived") is not None
    # Отзыв основания, на котором стоит вывод: вывод исчезает, но утверждение
    # выживает на независимом втором основании.
    assert store.retract("proof:one", writer=_REVISION) is True
    assert core.read_fact("derived") is None
    assert core.read_fact("negation").eligible_support_ids == ("proof:two",)
    # Отзыв последнего основания исключает и само утверждение.
    assert store.retract("proof:two", writer=_REVISION) is True
    assert core.read_fact("negation") is None
    # История изменений сохранена и переживает перезагрузку.
    audit = core.read_knowledge("negation", audit=True)
    types = [row["type"] for row in audit.history]
    assert types.count("SUPPORT_RETRACTED") == 2
    assert "CASCADE_SUPERSEDED" in types
    reloaded = open_store(path)
    assert reloaded._core.read_fact("negation") is None
    assert reloaded._core.read_fact("derived") is None
    assert [row["type"] for row in reloaded._core.read_knowledge("negation", audit=True).history] == types


def test_retraction_is_idempotent(tmp_path):
    store = open_store(tmp_path / "ledger")
    assert submit(store, "one").outcome == TerminalOutcome.APPLIED
    assert store.retract("proof:one", writer=_REVISION) is True
    # Повторный отзыв того же основания — no-op, состояние не меняется.
    assert store.retract("proof:one", writer=_REVISION) is False
    assert store._core.read_fact("negation") is None


def test_reaccession_restores_visibility(tmp_path):
    store = open_store(tmp_path / "ledger")
    assert submit(store, "one").outcome == TerminalOutcome.APPLIED
    core = store._core
    assert store.retract("proof:one", writer=_REVISION) is True
    assert core.read_fact("negation") is None
    # Новое независимое основание возвращает утверждение в доступные факты.
    ops = (StoreOp("ADD_ROOT_SUPPORT", dict(record_id="proof:three", conclusion_ref="negation",
                                            kind="ROOT", ground_type="O", source_tag=["three", 1],
                                            reading_support_refs=[]), ("F1",)),)
    decision = journal_plan(store, ops, run_id="run:three", observation_id="three",
                            version=1, batch_hash="batch:three")
    assert store.commit_transaction(ops, decision.marker, decision, writer=_FORMALIZATION).outcome == TerminalOutcome.APPLIED
    fact = core.read_fact("negation")
    assert fact is not None
    assert fact.eligible_support_ids == ("proof:three",)
    types = [row["type"] for row in core.read_knowledge("negation", audit=True).history]
    assert types == ["CREATED", "SUPPORT_ADDED", "SUPPORT_RETRACTED",
                     "CASCADE_SUPERSEDED", "SUPPORT_ADDED", "REACCESSIBLE"]