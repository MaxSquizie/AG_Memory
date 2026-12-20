from ah.formalizer.write_permissions import _FORMALIZATION, _REVISION
import pytest

from ah.core import AHCore
from ah.core.journal import JournalChannel
from ah.formalizer.canonical_ledger import digest
from ah.formalizer.store_interface import StoreOp, TerminalOutcome
from ah.incremental.admission import IncrementalStore
from ah.model import ActantRole
from tools.formalizer_v7_test_support import journal_plan


def open_store(path):
    core = AHCore()
    return IncrementalStore(core.store, JournalChannel(path), core)


def plan(source, changes=None):
    tag = [source, 1]
    roles = {"SUBJECT": "team"}
    proposition = {"predicate": "template", "actants": roles}
    key = digest(proposition)
    specs = [
        ("ENSURE_ENTITY", dict(uid="a", name="Иван")),
        ("ENSURE_ENTITY", dict(uid="b", name="Мария")),
        ("ENSURE_GROUP", dict(uid="team", members=["a", "b"])),
        ("ENSURE_TEMPLATE", dict(uid="template", predicate_form="выступать", roles=["SUBJECT"],
                                 semantic_status="UNLINKED")),
        ("ENSURE_NODE", dict(uid="event", template_ref="template", actants=roles, proposition=proposition,
                             content_key=key, temporal_mode="STATE", semantic_status="UNLINKED")),
        ("ENSURE_FUNCTION", dict(uid="negation", function_id="NOT", operands=["event"],
                                 content_key=key, polarity=False)),
        ("MATERIALIZE_USAGE_LINK", dict(link_id="usage", kind="OPERATOR", position=0,
                                        parent_ref="negation", node_ref="event")),
        ("ADD_ROOT_SUPPORT", dict(record_id="proof:"+source, conclusion_ref="negation",
                                  kind="ROOT", ground_type="O", source_tag=tag)),
        ("DECLARE_FRAGMENT", dict(fragment_id="F1", node_ref="negation", content_key=key,
                                  source_tag=tag, proposition=proposition, polarity=False)),
    ]
    return tuple(StoreOp(op, payload | (changes or {}).get(payload.get("uid", op), {}), ("F1",))
                 for op, payload in specs)


def submit(store, source, changes=None):
    ops = plan(source, changes)
    decision = journal_plan(store, ops, run_id="run:"+source, observation_id=source, version=1,
                            batch_hash="batch:"+source)
    return store.commit_transaction(ops, decision.marker, decision, writer=_FORMALIZATION)


def test_one_graph_with_two_independent_observations_and_replay(tmp_path):
    path = tmp_path / "ledger"
    store = open_store(path)
    assert submit(store, "one").outcome == TerminalOutcome.APPLIED
    before = set(store._core.store.all_uids())
    changes = {"team": {"members": ["b", "a"]}, "a": {"name": "он", "reference_existing": True}}
    assert submit(store, "two", changes).outcome == TerminalOutcome.APPLIED
    store = open_store(path)
    assert submit(store, "two", changes).idempotent_noop
    core = store._core
    assert set(core.store.all_uids()) == before
    group = core.read_knowledge("team")
    assert set(group.participants) == {"a", "b"}
    assert group.participants["a"].properties["name"].value == "Иван"
    assert core.read_fact("event") is None
    content = core.read_knowledge("event")
    assert content.element.actants[ActantRole.SUBJECT] == core.ref("team")
    assert content.element.template == core.ref("template")
    fact = core.read_fact("negation")
    assert fact.element.operands == (core.ref("event"),)
    assert fact.eligible_support_ids == ("proof:one", "proof:two")
    assert [row["type"] for row in fact.history] == ["CREATED", "SUPPORT_ADDED", "SUPPORT_ADDED"]
    store.retract_observation("one", 1, trigger_ref="withdraw-one", writer=_REVISION)
    assert core.read_fact("negation").eligible_support_ids == ("proof:two",)
    store.retract_observation("two", 1, trigger_ref="withdraw-two", writer=_REVISION)
    assert open_store(path)._core.read_fact("negation") is None


@pytest.mark.parametrize("changes", [
    {"a": {"name": "Пётр"}},
    {"team": {"members": ["b"]}},
    {"team": {"members": ["b", "b"]}},
    {"team": {"domain": "P"}},
    {"template": {"roles": ["SUBJECT", "OBJECT"]}},
    {"template": {"predicate_form": "уехать"}},
    {"event": {"actants": {"SUBJECT": "a"}}},
    {"negation": {"function_id": "POSSIBLE"}},
    {"ADD_ROOT_SUPPORT": {"source_tag": ["other", 1]}},
    {"ADD_ROOT_SUPPORT": {"kind": "UNKNOWN"}},
    {"ADD_ROOT_SUPPORT": {"ground_type": "M"}},
    {"ADD_ROOT_SUPPORT": {"record_id": "proof:one"}},
])
def test_changed_identity_never_attaches_support_or_blocks_next_write(tmp_path, changes):
    store = open_store(tmp_path / "ledger")
    assert submit(store, "one").outcome == TerminalOutcome.APPLIED
    before = store._codec.export(store._core)
    result = submit(store, "bad", changes)
    assert result.outcome == TerminalOutcome.REJECTED_COMMIT_ELIGIBILITY
    assert store._codec.export(store._core) == before
    assert not store.pending_batches()
    assert submit(store, "two").outcome == TerminalOutcome.APPLIED
    assert store._core.read_fact("negation").eligible_support_ids == ("proof:one", "proof:two")


def test_direct_observations_can_support_an_existing_node_without_recreating_it(tmp_path):
    store = open_store(tmp_path / "ledger")
    assert submit(store, "one").outcome == TerminalOutcome.APPLIED
    core = store._core
    before = set(core.store.all_uids())
    ops = plan("two")[-2:]
    decision = journal_plan(store, ops, run_id="second", observation_id="two", version=1, batch_hash="second")
    result = store.commit_transaction(ops, decision.marker, decision, writer=_FORMALIZATION)
    assert result.outcome == TerminalOutcome.APPLIED
    assert not result.applied_uids
    assert set(core.store.all_uids()) == before
    assert core.read_fact("negation").eligible_support_ids == ("proof:one", "proof:two")


def test_legacy_typed_reference_and_grounds_reuse_identity():
    from ah.formalizer.graph_ops import handle_add_hypernode
    from ah.formalizer.support_som import InvalidFactGround

    core = AHCore()
    payload = dict(domain="C", predicate_form="жить", roles=["SUBJECT"],
                   actants={"SUBJECT": {"kind": "M", "form": "Иван", "uid": "person"}})
    with pytest.raises(InvalidFactGround):
        handle_add_hypernode(core, dict(payload, supports=["M"]))
    assert not core.store.all_uids()
    for ground in ("O", "W", "O"):
        handle_add_hypernode(core, dict(payload, supports=[ground]))
    node, = core.store.hypernodes_for_actant("person")
    assert {s.relation_id for s in core.resolve_supports(core.ref(node.uid))} == {"GROUND:O", "GROUND:W"}
