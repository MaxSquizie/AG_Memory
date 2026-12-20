# -*- coding: utf-8 -*-
"""P02.7 — Атомарность изменений.

Контракт: утверждения, связи, основания и временные ограничения записываются
совместно — одним транзакционным кадром канонического журнала; при сбое
частичное применение исключено, живое состояние не меняется ни на шаг.
"""
from ah.formalizer.write_permissions import _FORMALIZATION
import pytest

from ah.formalizer.canonical_ledger import digest
from ah.formalizer.store_interface import StoreOp, TerminalOutcome
from tools.formalizer_v7_test_support import journal_plan

from tests.incremental.test_knowledge_write import open_store, plan, submit


def _temporal_constraint(source):
    """ADD_TIME_ASSERTION: временное ограничение, привязанное к основанию."""
    return StoreOp("ADD_TIME_ASSERTION", dict(
        assertion_id="assertion:" + source,
        target_ref="negation",
        support_record_id="proof:" + source,
        region={"kind": "POINT", "point": 9},
        anchor=None,
        provenance={"source": {"kind": "OBSERVATION", "source_tag": [source, 1]},
                    "support": {"kind": "ROOT"}},
    ), ("F1",))


def test_single_transaction_records_nodes_links_grounds_and_temporal_constraint(tmp_path):
    """Один транзакционный кадр фиксирует все четыре вида изменений сразу."""
    store = open_store(tmp_path / "ledger")
    ops = plan("one") + (_temporal_constraint("one"),)
    decision = journal_plan(store, ops, run_id="run:one", observation_id="one",
                            version=1, batch_hash="batch:one")
    result = store.commit_transaction(ops, decision.marker, decision, writer=_FORMALIZATION)
    assert result.outcome == TerminalOutcome.APPLIED

    core = store._core
    ledger = store.ledger
    # Утверждение (факт) — узел и его видимость.
    assert core.read_fact("negation") is not None
    # Связь — usage-связь между узлами.
    assert "usage" in ledger.data["usage_links"]
    # Основание — корневое основание факта.
    assert "proof:one" in ledger.data["supports"]
    # Временное ограничение — assertion с областью действия.
    assertion = ledger.data["assertions"]["assertion:one"]
    assert assertion["status"] == "LIVE"
    assert assertion["region"]["kind"] == "POINT"
    # Факт доступен во временной точке основания.
    assert core.read_fact("negation", point=9) is not None


def test_torn_frame_from_crashed_transaction_is_excluded_on_recovery(tmp_path):
    """Сбой в середине записи кадра: рваный хвост отбрасывается при восстановлении."""
    path = tmp_path / "ledger"
    store = open_store(path)
    assert submit(store, "one").outcome == TerminalOutcome.APPLIED
    core = store._core
    before_uids = set(core.store.all_uids())

    # Сбой во время записи следующего транзакционного кадра: неполная строка.
    with open(path, "a", encoding="utf-8") as fh:
        fh.write('{"seq": 999, "channel": "canonical", "payload": {"kind": "canonical_u')

    reloaded = open_store(path)
    rcore = reloaded._core
    # Восстановленное состояние совпадает с состоянием до сбоя — частичного
    # применения прерванной транзакции нет.
    assert set(rcore.store.all_uids()) == before_uids
    assert rcore.read_fact("negation") is not None
    assert reloaded.read_global_head() == 4


def test_failed_transaction_applies_nothing_partially(tmp_path):
    """Отказ посреди применения: живое состояние не меняется ни на шаг."""
    store = open_store(tmp_path / "ledger")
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
    result = store.commit_transaction(ops, decision.marker, decision, writer=_FORMALIZATION)
    assert result.outcome == TerminalOutcome.REJECTED_COMMIT_ELIGIBILITY

    # Частичное применение исключено: первая операция не оставила следа.
    assert set(core.store.all_uids()) == before_uids
    assert not core.store.has_uid("newentity")