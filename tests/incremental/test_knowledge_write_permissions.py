# -*- coding: utf-8 -*-
"""P02.8 — Разграничение прав записи.

Контракт: механизму формализации разрешено записывать полученные сведения,
механизму логического вывода — доказанные следствия, механизму пересмотра —
изменять актуальность знаний. Остальным механизмам доступ предоставлен только
на чтение. Проверка fail-closed: неизвестный op_type не записываем никем.
"""
from ah.formalizer.write_permissions import _FORMALIZATION, _REVISION
import pytest

from ah.formalizer.store_interface import StoreOp, TerminalOutcome
from ah.formalizer.write_permissions import (
    WRITE_PERMISSIONS, WritePermissionError, WriteRole, allowed_roles,
    authorize_plan, authorize_write,
)
from tools.formalizer_v7_test_support import journal_plan

from tests.incremental.test_knowledge_write import open_store, plan, submit

_F = WriteRole.FORMALIZATION
_I = WriteRole.INFERENCE
_R = WriteRole.REVISION


def test_formalization_writes_received_information(tmp_path):
    """Формализация пишет полученные сведения: план фактов применяется."""
    store = open_store(tmp_path / "ledger")
    assert submit(store, "one").outcome == TerminalOutcome.APPLIED
    assert store._core.read_fact("negation") is not None


def test_formalization_cannot_emit_revision_ops(tmp_path):
    """Формализации запрещено менять актуальность знаний через план записи."""
    store = open_store(tmp_path / "ledger")
    assert submit(store, "one").outcome == TerminalOutcome.APPLIED
    ops = (StoreOp("RETRACT", dict(assertion_id="negation"), ("F1",)),)
    decision = journal_plan(store, ops, run_id="run:bad", observation_id="bad",
                            version=1, batch_hash="batch:bad")
    with pytest.raises(WritePermissionError, match="WRITE_PERMISSION_DENIED:FORMALIZATION:RETRACT"):
        store.commit_transaction(ops, decision.marker, decision, writer=_FORMALIZATION)


def test_inference_cannot_emit_root_grounds_or_fragments():
    """Логическому выводу запрещено добавлять ROOT-основания и фрагменты."""
    for op_type in ("ADD_ROOT_SUPPORT", "DECLARE_FRAGMENT", "SET_IDENTITY_BINDING"):
        with pytest.raises(WritePermissionError, match=f"WRITE_PERMISSION_DENIED:INFERENCE:{op_type}"):
            authorize_write(_I, op_type)


def test_inference_may_emit_proven_consequences():
    """Логическому выводу разрешено записывать доказанные следствия."""
    for op_type in ("ADD_DERIVED_SUPPORT", "ADD_TIME_ASSERTION", "ENSURE_NODE",
                    "ENSURE_FUNCTION", "MATERIALIZE_USAGE_LINK"):
        authorize_write(_I, op_type)  # не бросает


def test_revision_cannot_emit_fact_ops():
    """Пересмотру запрещено записывать новые сведения."""
    for op_type in ("ADD_ROOT_SUPPORT", "DECLARE_FRAGMENT", "ENSURE_ENTITY"):
        with pytest.raises(WritePermissionError, match=f"WRITE_PERMISSION_DENIED:REVISION:{op_type}"):
            authorize_write(_R, op_type)


def test_revision_owns_retraction_family():
    """Семейство отзыва принадлежит только роли пересмотра."""
    for op_type in ("RETRACT", "RETRACT_OBSERVATION", "SUPERSEDE_OBSERVATION", "RETRACT_USAGE_LINK"):
        assert allowed_roles(op_type) == frozenset({_R})


def test_retraction_rejects_non_revision_writer(tmp_path):
    """Методы отзыва отклоняют запись не-пересмотрщиком до захвата журнала."""
    store = open_store(tmp_path / "ledger")
    assert submit(store, "one").outcome == TerminalOutcome.APPLIED
    with pytest.raises(WritePermissionError, match="WRITE_PERMISSION_REQUIRED:REVISION"):
        store.retract_observation("one", 1, trigger_ref="t", writer=_F)
    # Знание не тронуто: отказ произошёл до изменения состояния.
    assert store._core.read_fact("negation") is not None


def test_retraction_with_revision_grant(tmp_path):
    store = open_store(tmp_path / "ledger")
    assert submit(store, "one").outcome == TerminalOutcome.APPLIED
    store.retract_observation("one", 1, trigger_ref="withdraw", writer=_REVISION)
    assert store._core.read_fact("negation") is None


def test_unknown_op_type_is_fail_closed():
    """Неизвестный op_type не записываем ни одной ролью."""
    with pytest.raises(WritePermissionError, match="WRITE_PERMISSION_UNKNOWN_OP:ADD_ELEMENT"):
        authorize_write(_F, "ADD_ELEMENT")
    assert allowed_roles("ADD_ELEMENT") == frozenset()


def test_invalid_writer_role_is_rejected():
    """Роль вне перечня WriteRole отклоняется."""
    with pytest.raises(WritePermissionError, match="WRITE_PERMISSION_INVALID_ROLE"):
        authorize_write("formalization", "ADD_ROOT_SUPPORT")


def test_authorize_plan_rejects_whole_plan_on_first_denial():
    """authorize_plan отклоняет план целиком, если хотя бы одна операция запрещена."""
    ops = (
        StoreOp("ENSURE_NODE", dict(uid="a"), ("F1",)),  # inference-allowed
        StoreOp("RETRACT", dict(assertion_id="negation"), ("F1",)),
    )
    with pytest.raises(WritePermissionError, match="WRITE_PERMISSION_DENIED:INFERENCE:RETRACT"):
        authorize_plan(_I, ops)


def test_every_known_op_type_has_at_least_one_role():
    """Матрица покрывает все известные op-типы: нет «забытых» записей."""
    for op_type, roles in WRITE_PERMISSIONS.items():
        assert roles, f"{op_type} не записываем ни одной ролью"
        assert all(isinstance(r, WriteRole) for r in roles)

def test_reader_cannot_change_published_state(tmp_path):
    path = tmp_path / "ledger"
    store = open_store(path)
    submit(store, "one")
    head = store.read_global_head()
    for writer in (None, _R, _FORMALIZATION, object()):
        with pytest.raises(WritePermissionError):
            store.retract("proof:one", writer=writer)
    with pytest.raises(WritePermissionError):
        with store.canonical_transaction("direct"):
            pytest.fail()
    with pytest.raises(WritePermissionError):
        store.commit_transaction((), None, None)
    with store.canonical_read() as view:
        uid = view.ensure_abstract_symbol("пример").uid
    assert not store.has_uid(uid)
    assert store.read_global_head() == head
    assert open_store(path)._core.read_fact("negation")


def test_journal_does_not_grant_authority(tmp_path):
    from ah.formalizer.store_interface import JournalRecord

    store = open_store(tmp_path / "ledger")
    head = store.read_global_head()
    for kind in ("BATCH", "canonical_unit"):
        with pytest.raises(WritePermissionError):
            store.append_journal("observation", JournalRecord("observation", "r", {"kind": kind}))
    assert store.read_global_head() == head
