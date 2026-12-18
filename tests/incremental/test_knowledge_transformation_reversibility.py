# -*- coding: utf-8 -*-
"""P02.10 — Обратимость преобразования.

Контракт: при неудачном или прерванном преобразовании базы восстанавливается
исходное состояние без потери данных. Журнал неизменяем (append-only), рваный
хвост прерванной записи отбрасывается при восстановлении, черновик отбрасывается
при сбое применения — живое состояние не меняется ни на шаг.
"""
from ah.formalizer.store_interface import StoreOp, TerminalOutcome
from tools.formalizer_v7_test_support import journal_plan

from tests.incremental.test_knowledge_write import open_store, submit


def test_failed_transformation_restores_original_state_without_data_loss(tmp_path):
    """Неудачное преобразование: живое состояние остаётся прежним, данные не потеряны."""
    path = tmp_path / "ledger"
    store = open_store(path)
    assert submit(store, "one").outcome == TerminalOutcome.APPLIED
    core = store._core
    before_uids = set(core.store.all_uids())

    # Валидная первая операция + невалидная вторая (недопустимый тип основания).
    ops = (
        StoreOp("ENSURE_ENTITY", dict(uid="newentity", name="Тест"), ("F1",)),
        StoreOp("ADD_ROOT_SUPPORT", dict(record_id="bad:proof", conclusion_ref="negation",
                                         kind="ROOT", ground_type="INVALID",
                                         source_tag=["x", 1]), ("F1",)),
    )
    decision = journal_plan(store, ops, run_id="run:bad", observation_id="bad",
                            version=1, batch_hash="batch:bad")
    result = store.commit_transaction(ops, decision.marker, decision)
    assert result.outcome == TerminalOutcome.REJECTED_COMMIT_ELIGIBILITY

    # Исходное состояние восстановлено: ни одна операция отказа не оставила следа.
    assert set(core.store.all_uids()) == before_uids
    assert not core.store.has_uid("newentity")
    assert core.read_fact("negation") is not None
    # Повторное открытие по-прежнему даёт согласованное состояние без потерь.
    assert open_store(path)._core.read_fact("negation") is not None


def test_interrupted_transformation_recovers_and_store_keeps_working(tmp_path):
    """Прерванное преобразование: рваный хвост отбрасывается, работа продолжается."""
    path = tmp_path / "ledger"
    store = open_store(path)
    assert submit(store, "one").outcome == TerminalOutcome.APPLIED
    before_uids = set(store._core.store.all_uids())
    before_head = store.read_global_head()

    # Прерывание во время записи следующего кадра: неполная строка.
    with open(path, "a", encoding="utf-8") as fh:
        fh.write('{"seq": 999, "channel": "canonical", "payload": {"kind": "canonical_u')

    reloaded = open_store(path)
    # Исходное состояние восстановлено без потери данных.
    assert set(reloaded._core.store.all_uids()) == before_uids
    assert reloaded.read_global_head() == before_head
    assert reloaded._core.read_fact("negation") is not None

    # Хранилище продолжает работать после восстановления: новое преобразование применяется.
    assert submit(reloaded, "two").outcome == TerminalOutcome.APPLIED
    assert reloaded._core.read_fact("negation") is not None
    # И повторное открытие по-прежнему даёт согласованное состояние.
    assert open_store(path)._core.read_fact("negation") is not None