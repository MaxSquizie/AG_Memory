from ah.formalizer.write_permissions import _REVISION
from copy import deepcopy

import pytest

from ah.core import AHCore
from ah.core.journal import JournalChannel
from ah.formalizer.run_binding import InterpretationRunBinding
from ah.incremental.admission import IncrementalStore
from ah.incremental.driver import Turn
from ah.incremental.ir_compiler import commit_frontier
from ah.model import ActantRole, Domain
from tools.formalizer_v7_test_support import NativeSelector, role, test_release as release_for


@pytest.fixture
def memory(tmp_path, complete_clause, register_symbols):
    core = AHCore()
    release = release_for(core, [("READ", "читать", "VERB", [role("SUBJECT")], "STATE", "Read a text")])
    register_symbols(core, release)
    journal = JournalChannel(tmp_path / "ledger")
    store = IncrementalStore(core.store, journal, core)
    binding = InterpretationRunBinding(journal)

    def commit(source, text="Иван читает.", point=None, refs=()):
        step = complete_clause().process(text, Turn(source, event_point=point))[-1]
        result = commit_frontier(step, text, store, binding, release, NativeSelector(), references=refs)[1]
        assert result.applied
        uid, = result.node_refs
        return uid

    return core, store, commit


def test_read_participants_and_history_without_writing(memory):
    core, store, commit = memory
    uid = commit("s", point=9)
    before = deepcopy(store.ledger.data)
    head = store.read_global_head()
    view = core.read_fact(uid, point=9)
    actor = view.element.actants[ActantRole.SUBJECT].uid
    entity = core.read_knowledge(actor)
    assert entity.element == view.participants[actor]
    assert not entity.fact_visible and core.read_fact(actor) is None
    assert entity.bindings
    assert [e["type"] for e in view.history] == ["CREATED", "SUPPORT_ADDED"]
    assert view.assertions[0]["region"]["point"] == 9
    assert view.supports[0]["record_id"] == view.eligible_support_ids[0]
    assert core.read_fact(uid, point=10) is None
    assert core.read_fact(uid, window=(8, 9))
    view.element.meta.clear()
    view.participants[actor].meta.clear()
    view.supports[0]["status"] = "RETRACTED"
    view.history[0].clear()
    assert store.ledger.data == before
    assert store.read_global_head() == head
    assert core.read_fact(uid).element.meta
    assert core.read_knowledge(actor).element.meta


def test_negated_operand_is_content_only(memory):
    core, store, commit = memory
    uid = commit("negative", "Иван не читает.")
    negation = core.read_fact(uid)
    child = negation.element.operands[0].uid
    view = core.read_knowledge(child)
    assert view.content_accessible and not view.fact_visible
    assert view.usages[0]["parent_ref"] == uid
    assert core.read_fact(child) is None
    store.retract(negation.eligible_support_ids[0], writer=_REVISION)
    assert core.read_knowledge(child) is None
    assert not core.read_knowledge(child, audit=True).content_accessible


def test_independent_dates_retraction_and_reload(memory, tmp_path):
    core, store, commit = memory
    uid = commit("first", point=9)
    first = core.read_fact(uid)
    actor = first.element.actants[ActantRole.SUBJECT].uid
    assert commit("second", point=14, refs=((0, actor, first.eligible_support_ids),)) == uid
    morning = core.read_fact(uid, point=9)
    evening = core.read_fact(uid, point=14)
    assert morning.eligible_support_ids != evening.eligible_support_ids
    assert core.read_fact(uid, point=12) is None
    assert len(evening.assertions) == 2
    store.retract(evening.eligible_support_ids[0], writer=_REVISION)
    restored = AHCore()
    IncrementalStore(restored.store, JournalChannel(tmp_path / "ledger"), restored)
    assert restored.read_fact(uid, point=14) is None
    view = restored.read_fact(uid, point=9)
    assert view.eligible_support_ids == morning.eligible_support_ids
    assert view.history[-1]["type"] == "SUPPORT_RETRACTED"
    assert len(view.supports) == 2


def test_legacy_read_and_unknown_ids():
    core = AHCore()
    who = core.add_entity(Domain.C)
    symbol = core.add_abstract_symbol({"спать"})
    template = core.add_template(Domain.C, core.ref(symbol.uid), (ActantRole.SUBJECT,))
    node, _ = core.add_hypernode(Domain.C, core.ref(template.uid), {ActantRole.SUBJECT: core.ref(who.uid)}, 0.6)
    assert core.read_fact(node.uid).participants[who.uid] == who
    assert core.read_fact(node.uid, point=9) is None
    assert core.read_knowledge("missing") is None
    assert core.store._state.formalizer_state == {}
    with pytest.raises(ValueError):
        core.read_knowledge(node.uid, point=0, window=(0, 1))
    with pytest.raises(ValueError):
        core.read_knowledge(node.uid, window=(1, 0))


def test_retracted_date_cannot_authorize_point_or_window(memory):
    core, store, commit = memory
    uid = commit("time", point=0)
    fact = core.read_fact(uid, point=0)
    aid, = fact.eligible_assertion_ids
    assert store.retract(aid, writer=_REVISION)
    assert core.read_fact(uid, point=0) is None
    assert core.read_fact(uid, window=(-1, 1)) is None
    undated = core.read_fact(uid)
    assert undated.eligible_assertion_ids == ()
    assert undated.assertions[0]["status"] == "RETRACTED"


def test_read_refreshes_after_external_change_and_keeps_old_view(memory, tmp_path):
    core, store, commit = memory
    other = AHCore()
    IncrementalStore(other.store, JournalChannel(tmp_path / "ledger"), other)
    uid = commit("s")
    prior = other.read_fact(uid)
    assert prior == core.read_fact(uid)
    store.retract(prior.eligible_support_ids[0], writer=_REVISION)
    assert other.read_fact(uid) is None
    audit = other.read_knowledge(uid, audit=True)
    assert not audit.fact_visible
    assert audit.history[-1]["type"] == "CASCADE_SUPERSEDED"
    assert prior.fact_visible and prior.history[-1]["type"] == "SUPPORT_ADDED"
