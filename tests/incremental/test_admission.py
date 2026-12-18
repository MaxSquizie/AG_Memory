from dataclasses import replace

import pytest

from ah.core import AHCore
from ah.core.journal import JournalChannel
from ah.formalizer.canonical_ledger import CanonicalLedger
from ah.formalizer.run_binding import InterpretationRunBinding
from ah.incremental.admission import IncrementalStore, append_edge
from ah.incremental.driver import Driver, Turn
from ah.incremental.ir_compiler import commit_frontier
from tools.formalizer_v7_test_support import NativeSelector, native_fixture, role, test_release as release_for


def test_conflict_masks_all_matching_paths_only_until_addressed_resolution(tmp_path, complete_clause, register_symbols):
    path = tmp_path / "ledger"
    core = AHCore()
    release = release_for(core, [(key, lemma, "VERB", [role("SUBJECT")], "STATE", meaning)
                                 for key, lemma, meaning in (("READ", "читать", "Read a text"), ("SLEEP", "спать", "Be asleep"), ("WALK", "гулять", "Take a walk"))])
    register_symbols(core, release)
    journal = JournalChannel(path)
    store = IncrementalStore(core.store, journal, core)
    binding = InterpretationRunBinding(journal)

    def commit(source, text, grounds=(), point=None):
        step = complete_clause().process(text, Turn(source, event_point=point))[-1]
        refs = ((0, person, grounds),) if grounds else ()
        return commit_frontier(step, text, store, binding, release, NativeSelector(), references=refs)[1]

    anchor, = commit("anchor", "Иван спит.").node_refs
    person = store.ledger.data["nodes"][anchor]["actants"]["SUBJECT"]
    base = tuple(store.ledger.paths())
    p, = commit("s1", "Иван читает.", base).node_refs
    first = tuple(store.ledger.paths().difference(base))
    assert commit("s2", "Иван читает.", base).node_refs == (p,)
    dependent, = commit("dependent", "Иван гуляет.", first).node_refs
    assert commit("time", "Иван читает.", base, 10).applied
    assert commit("s3", "Иван не читает.", base).terminal == "REJECTED_CONFLICT_ADMISSION"
    assert store.ledger.query(p, point=10)["answer"] == "YES"
    assert first[0] not in store.ledger.paths()
    assert dependent not in store.ledger.f_visible()
    assert store.ledger.data["supports"][first[0]]["status"] == "LIVE"
    assert dependent in CanonicalLedger(store.ledger.data).f_visible()
    assert core.read_fact(dependent) is None
    assert core.store.formalizer_fact_visible(dependent) is False
    assert core.read_fact(p, point=10) is not None
    with pytest.raises(ValueError, match="REFERENCE_UNKNOWN"):
        commit("stale", "Иван гуляет.", first)
    assert commit("independent", "Иван гуляет.", base).node_refs == (dependent,)
    assert dependent in store.ledger.f_visible()
    recovered = AHCore()
    store = IncrementalStore(recovered.store, JournalChannel(path), recovered)
    store.recover_from_head()
    assert first[0] not in store.ledger.paths()
    assert anchor in store.ledger.f_visible()
    reports = list(store.ledger.data["reports"])
    assert len(reports) == 2
    store.resolve(reports[0], trigger_ref="confirm-first")
    assert first[0] not in store.ledger.paths()
    store.resolve(reports[1], trigger_ref="confirm-second")
    assert first[0] in store.ledger.paths()


def test_completion_requires_licensed_source_and_keeps_old_node(tmp_path, complete_clause):
    store, binding, release = native_fixture(tmp_path / "ledger")
    text = "Иван читает."
    step = complete_clause().process(text, Turn("s", scope="room"))[-1]
    _, first = commit_frontier(step, text, store, binding, release, NativeSelector())
    uid, = first.node_refs
    support, = store.ledger.paths()
    previous = store.ledger.data["nodes"][uid]["actants"].copy()
    source = Turn("a", reply_to="s", scope="room")
    params = dict(src=uid, rel="OBJECT", dst="книгу", provenance=source, scope="room",
                  slot_id="OBJECT", grounds=(support,))
    for change in (dict(grounds=()), dict(provenance=replace(source, reply_to=None)), dict(scope="other"),
                   dict(slot_id="SUBJECT", rel="SUBJECT"), dict(dst="книгу он купил вчера")):
        with pytest.raises(ValueError):
            append_edge(store, binding, release, NativeSelector(), **(params | change))
        assert store.ledger.f_visible() == {uid}
    _, second = append_edge(store, binding, release, NativeSelector(), **params)
    current, = second.node_refs
    assert store.ledger.data["supports"][support]["status"] == "SUPERSEDED"
    assert store.ledger.data["nodes"][uid]["actants"] == previous
    assert store.ledger.data["nodes"][current]["actants"]["SUBJECT"] == previous["SUBJECT"]
    assert store.ledger.f_visible() == {current}
