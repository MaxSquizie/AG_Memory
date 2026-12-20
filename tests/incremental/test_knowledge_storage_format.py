# -*- coding: utf-8 -*-
"""P02.9 — Совместимость форматов хранения.

Контракт: существующая база знаний загружается, новые типы данных сохраняются;
при преобразовании (сохранение → загрузка) сохраняются идентификаторы элементов,
связи, основания, временные ограничения и история изменений.
"""
from ah.formalizer.write_permissions import _FORMALIZATION
import json

from ah.formalizer.canonical_ledger import CanonicalLedger
from ah.formalizer.store_interface import StoreOp, TerminalOutcome
from tools.formalizer_v7_test_support import journal_plan

from tests.incremental.test_knowledge_write import open_store, plan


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


def _commit_full(store, source):
    """Полный план: элементы, связь, основание, временное ограничение."""
    ops = plan(source) + (_temporal_constraint(source),)
    decision = journal_plan(store, ops, run_id="run:" + source, observation_id=source,
                            version=1, batch_hash="batch:" + source)
    return store.commit_transaction(ops, decision.marker, decision, writer=_FORMALIZATION)


def _snapshot(led):
    """Пять сохраняемых сущностей: идентификаторы, связи, основания, время, история."""
    return {
        "nodes": sorted(led.data["nodes"]),
        "usage_links": sorted(led.data["usage_links"]),
        "supports": sorted(led.data["supports"]),
        "assertions": {a: led.data["assertions"][a]["region"] for a in led.data["assertions"]},
        "events": json.loads(json.dumps(led.data["events"], sort_keys=True)),
    }


def test_codec_round_trip_preserves_identifiers_links_grounds_temporal_and_history(tmp_path):
    """Сохранение → загрузка снимка не теряет ни одну из пяти сущностей."""
    store = open_store(tmp_path / "ledger")
    assert _commit_full(store, "one").outcome == TerminalOutcome.APPLIED
    before = _snapshot(store.ledger)
    payload = store._codec.export(store._core)
    bundle = store._codec.import_payload(payload)
    after = _snapshot(CanonicalLedger(bundle.core.store._state.formalizer_state))
    assert after == before
    # Факт и его основание доступны после преобразования.
    assert bundle.core.read_fact("negation") is not None


def test_existing_base_reloads_from_journal(tmp_path):
    """Существующая база знаний загружается из журнала без потери данных."""
    path = tmp_path / "ledger"
    store = open_store(path)
    assert _commit_full(store, "one").outcome == TerminalOutcome.APPLIED
    before = _snapshot(store.ledger)
    reloaded = open_store(path)
    assert _snapshot(reloaded.ledger) == before
    assert reloaded._core.read_fact("negation") is not None
    assert reloaded.read_global_head() == store.read_global_head()


def test_schema_version_is_persisted_and_accepted(tmp_path):
    """Снимок содержит версию схемы и успешно принимается при загрузке."""
    store = open_store(tmp_path / "ledger")
    assert _commit_full(store, "one").outcome == TerminalOutcome.APPLIED
    payload = store._codec.export(store._core)
    assert payload["schema_version"] == 1
    bundle = store._codec.import_payload(payload)  # не бросает
    assert bundle.core is not None


def test_old_base_missing_new_ledger_fields_loads():
    """Старая база без новых полей ledger грузится: недостающие ключи проставляются."""
    old = {"nodes": {}, "supports": {}, "events": []}
    led = CanonicalLedger(old)
    for key in ("assertions", "usage_links", "rx_cache", "open_template_links",
                "goal_paths", "observations", "bindings", "closed_reports"):
        assert key in led.data, f"поле {key} не проставлено для старой базы"

def legacy_file(tmp_path):
    store = open_store(tmp_path / "legacy")
    _commit_full(store, "one")
    codec = store._codec
    payload = codec.export(store._core)
    metadata = payload["store_metadata"]
    metadata.pop("ledger_version")
    metadata["formalizer_state"].pop("closed_reports")
    payload["extension"] = {"unrecognized": [12, 3]}
    codec.path.write_text(json.dumps(payload), encoding="utf-8")
    return codec, json.loads(codec.path.read_bytes())


def test_upgrade_file_and_load_legacy_without_modifying_input(tmp_path):
    codec, old = legacy_file(tmp_path)
    assert codec.load().core.read_fact("negation")
    assert json.loads(codec.path.read_bytes()) == old
    assert codec.migrate()
    expected = json.loads(json.dumps(old))
    expected["store_metadata"]["ledger_version"] = 1
    expected["store_metadata"]["formalizer_state"]["closed_reports"] = {}
    assert json.loads(codec.path.read_bytes()) == expected
    assert codec.load().core.read_fact("negation")
    assert not codec.migrate()


def test_future_ledger_format_is_not_silently_downgraded(tmp_path):
    import pytest
    from ah.core.persistence import PersistenceError

    codec, old = legacy_file(tmp_path)
    old["store_metadata"]["ledger_version"] = 2
    raw = json.dumps(old).encode()
    codec.path.write_bytes(raw)
    with pytest.raises(PersistenceError, match="Unsupported ledger"):
        codec.migrate()
    assert codec.path.read_bytes() == raw
