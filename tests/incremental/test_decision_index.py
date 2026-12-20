from dataclasses import replace

import pytest

from ah.core.journal import JournalChannel
from ah.formalizer.addressing import candidate_id, decision_id, source_tag
from ah.formalizer.commit_stage import commit
from ah.formalizer.decision_index import build_index, probe_record
from ah.formalizer.state import Decision, FormalizationState, Ground
from ah.incremental.probes import Probe
from tests.incremental.test_knowledge_write import open_store


def test_ordered_roles_and_unordered_alternatives():
    tag = source_tag("obs", 1)

    def key(payload, spans=((1, 3), (6, 8)), version=1):
        return candidate_id(("obs", version), "relation", spans, "grammar", payload)

    first, second = key(["a", "b"]), key(["b", "a"])
    assert first != second
    assert first != key(["a", "b"], ((6, 8), (1, 3)))
    assert first != key(["a", "b"], version=2)
    assert key({"a": 1, "b": False}) == key({"b": False, "a": 1})
    assert key({"b": False}) != key({"b": 0})
    ref = decision_id(tag, "target", (first, second))
    assert ref == decision_id(tag, "target", (second, first))
    assert ref not in (first, second, decision_id(tag, "source", (first, second)))
    assert ref != decision_id(tag, "target", [first])
    with pytest.raises(ValueError):
        key(float("nan"))
    with pytest.raises(ValueError):
        source_tag("obs", True)


def test_probe_number_is_not_a_candidate_identity():
    tag = ("obs", 7)
    probe = Probe(
        "src",
        (0, 3),
        "Which?",
        ("A", "B"),
        ("1",),
        "role",
        (0, 4),
        ("frame",),
        effect="selected=1",
    )
    swapped = replace(probe, options=("B", "A"), responses=("2",), effect="selected=2")
    first, second = probe_record(tag, probe), probe_record(tag, swapped)
    assert first["decision_id"] == second["decision_id"]
    assert first["selected_ids"] == second["selected_ids"]
    assert first["receipt_ref"] != second["receipt_ref"]


def test_unresolved_choice_survives_without_publication(tmp_path):
    path = tmp_path / "ledger"
    store = open_store(path)
    state = FormalizationState.new("Он пришёл")
    decision = Decision("reference", "tok:0:2", ("a", "b"), outcome="UNRESOLVED")
    decision.grounds.extend(
        [Ground("M", "selection", "a"), Ground("P", "active source", "b")]
    )
    state.decisions["local"] = decision
    state.context_reads.append({"lookup_key": "missing", "result": []})
    commit(state, store, run_id="run")
    key = build_index(state)["aliases"]["local"]["decision_id"]
    restored = open_store(path)
    head = restored.read_global_head()
    result = restored.read_decision(key)
    assert result["text"] == state.text
    assert result["decision"]["selected_ids"] == []
    assert not result["decision"]["truth_grounds"]
    assert len(result["decision"]["interpretation_grounds"]) == 2
    assert result["context_reads"] == state.context_reads
    assert not restored.ledger.f_visible()
    assert restored.read_global_head() == head
    assert restored.read_decision("missing") is None
    journal = JournalChannel(path)
    entry = journal.scan_unprocessed(payload_kinds={"RESOLUTION"})[0]["payload"]
    entry["observation"]["text"] = "Иное"
    journal.append("resolution_log", entry)
    with pytest.raises(ValueError, match="INTEGRITY_ERROR"):
        restored.read_decision(key)


def test_resolution_replay_is_idempotent_and_rejects_changed_choice(tmp_path):
    store = open_store(tmp_path / "ledger")
    state = FormalizationState.new("Он пришёл")
    choice = Decision("reference", "tok:0:2", ("a", "b"), selected=("a",))
    state.decisions["local"] = choice
    commit(state, store, run_id="run")
    head = store.read_global_head()
    commit(state, store, run_id="run")
    assert store.read_global_head() == head
    for changed in ("b", "unknown"):
        choice.selected = (changed,)
        with pytest.raises(ValueError, match="INTEGRITY_ERROR"):
            commit(state, store, run_id="run")
    assert store.read_global_head() == head
