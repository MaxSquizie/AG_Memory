from unittest.mock import patch

import pytest

from ah.incremental.driver import Driver, Turn
from ah.incremental.ir_compiler import commit_frontier
from tools.formalizer_v7_test_support import NativeSelector, native_fixture


def test_sealed_scope_only_survives_restart_and_replay(tmp_path):
    path = tmp_path / "ledger"
    store, binding, release = native_fixture(path)
    text = "Иван спит. Не каждый студент сдал экзамен и получил диплом."
    step = Driver().process(text, Turn("s"))[-1]
    _, report = commit_frontier(step, text, store, binding, release, NativeSelector())
    root, = report.node_refs
    assert report.applied and store.ledger.f_visible() == {root}
    nodes = store.ledger.data["nodes"]
    assert nodes[root]["function_id"] == "NOT"
    quantified, = nodes[root]["operands"]
    assert nodes[quantified]["function_id"] == "FORALL"
    variable, implication = nodes[quantified]["operands"]
    assert nodes[implication]["function_id"] == "IMPLIES"
    restriction, body = nodes[implication]["operands"]
    assert nodes[body]["function_id"] == "AND"
    assert len(nodes[body]["operands"]) == 2
    for leaf in [restriction, *nodes[body]["operands"]]:
        assert nodes[leaf]["actants"]["SUBJECT"] == variable
    store, binding, release = native_fixture(path)
    store.recover_from_head()
    support, = store.ledger.data["supports"].values()
    original = binding.input_snapshot(*support["source_tag"])
    assert original["frontier_evidence"]["source"] == ["s", text.index("Не"), len(text)-1]
    _, replay = commit_frontier(step, text, store, binding, release, NativeSelector())
    assert replay.batch_hash == report.batch_hash
    assert store.ledger.f_visible() == {root} and len(store.ledger.data["supports"]) == 1


def test_invalid_or_failed_frontier_never_partially_commits(tmp_path):
    store, binding, release = native_fixture(tmp_path / "ledger")
    text = "Если Иван придёт, Мария обрадуется."
    steps = Driver().process(text, Turn("s"))
    for step, source in ((steps[1], text), (steps[-1], text.replace("Иван", "Олег"))):
        with pytest.raises(ValueError):
            commit_frontier(step, source, store, binding, release, NativeSelector())
    apply = store._apply

    def fail(draft, operations):
        apply(draft, operations)
        raise RuntimeError("interrupted")

    with patch.object(store, "_apply", fail), pytest.raises(RuntimeError, match="interrupted"):
        commit_frontier(steps[-1], text, store, binding, release, NativeSelector())
    assert not store.ledger.data["nodes"] and not store.ledger.data["supports"]
    store.recover_from_head()
    assert len(store.ledger.f_visible()) == 1
