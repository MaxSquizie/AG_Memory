from ah.formalizer.write_permissions import _REVISION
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
    (root,) = report.node_refs
    assert report.applied and store.ledger.f_visible() == {root}
    nodes = store.ledger.data["nodes"]
    assert nodes[root]["function_id"] == "NOT"
    (quantified,) = nodes[root]["operands"]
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
    (support,) = store.ledger.data["supports"].values()
    original = binding.input_snapshot(*support["source_tag"])
    assert original["frontier_evidence"]["source"] == ["s", text.index("Не"), len(text) - 1]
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


def test_instantiation_uses_membership_at_event_time_not_arrival(tmp_path, complete_clause, register_symbols):
    from ah.core import AHCore
    from ah.core.journal import JournalChannel
    from ah.formalizer.ah_adapter import AHStoreAdapter
    from ah.formalizer.goal_queries import prove_instances
    from ah.formalizer.run_binding import InterpretationRunBinding
    from tools.formalizer_v7_test_support import role, test_release

    for index, (event, membership, allowed) in enumerate(((None, None, True), (10, 10, True), (10, 11, False))):
        core = AHCore()
        release = test_release(
            core,
            [
                ("STUDENT", "студент", "NOUN", [role("SUBJECT")]),
                ("READ", "читать", "VERB", [role("SUBJECT")]),
            ],
        )
        register_symbols(core, release)
        journal = JournalChannel(tmp_path / str(index))
        store = AHStoreAdapter(core.store, journal, core)
        binding = InterpretationRunBinding(journal)
        for source, text, point in (
            ("rule", "Каждый студент читает.", event),
            ("member", "Иван — студент.", membership),
        ):
            step = complete_clause().process(text, Turn(source, event_point=point))[-1]
            _, report = commit_frontier(step, text, store, binding, release, NativeSelector())
            assert report.applied
        before = store.ledger.f_visible()
        prove_instances(store, "fixture:T:READ", {}, point=event)
        derived = store.ledger.f_visible() - before
        assert len(derived) == int(allowed)
        if allowed:
            person = store.ledger.data["nodes"][report.node_refs[0]]["actants"]["SUBJECT"]
            assert store.ledger.data["nodes"][next(iter(derived))]["actants"] == {"SUBJECT": person}


def test_reply_has_two_source_addresses_and_one_grounded_assertion(tmp_path):
    from ah.incremental.ir_compiler import commit_answer
    from ah.model import Domain

    store, binding, release = native_fixture(tmp_path / "ledger")
    participants = [store._core.add_entity(Domain.C).uid for _ in range(2)]
    driver = Driver()
    driver.process("Что ты читал?", Turn("question", *participants))
    assert not store.ledger.f_visible()
    answer = driver.process("Книгу.", Turn("reply", *reversed(participants), reply_to="question"))[-1]
    _, report = commit_answer(driver, answer, store, binding, release, NativeSelector())
    (node,) = store.ledger.f_visible()
    assert store.ledger.data["nodes"][node]["actants"]["SUBJECT"] == participants[1]
    proof = binding.input_snapshot(report.observation_id, 1)["dialogue_ground"]
    assert proof["question"] == ["question", 0, 12] and proof["answer"] == ["reply", 0, 5]
    assert proof["reply_to"] == "question"


def test_relative_event_time_is_local_to_answer(tmp_path):
    store, binding, release = native_fixture(tmp_path / "ledger")
    from ah.incremental.ir_compiler import commit_answer
    from ah.model import Domain

    for who in ("A", "B"):
        store._core.add_entity(Domain.C, uid=who)
    from copy import deepcopy

    from tools.formalizer_v7_test_support import digest, sign_test_release

    m = deepcopy(release.manifest)
    for e in m["entries"]:
        if e["kind"] == "TemporalRules":
            e["entries"] = [{"pattern": "вчера", "kind": "DAY_INTERVAL", "day_offset": -1}]
    m["coverage_report"]["units_by_kind"]["TemporalRules"] = 1
    m["coverage_report"]["resource_content_sha256"] = digest(
        {k: m[k] for k in ("kind", "version", "schema_version", "entries", "dependency_versions")}
    )
    release, _ = sign_test_release(m)
    class TimeRole:
        def select_options(self,text,question,options):
            return str(options.index("TIME")+1)

    d = Driver(TimeRole())
    d.process("Что ты читал?", Turn("q", "A", "B"))
    unanchored = d.process("Книгу, которую Иван вчера купил.", Turn("u","B","A",reply_to="q"))[-1]
    state, rejected = commit_answer(d,unanchored,store,binding,release,NativeSelector())
    assert not rejected.applied and not store.ledger.f_visible()
    assert all(q.state == "OPEN" and not q.answers for q in d.questions.values())
    assert any(i.code=="INTERVAL_BOUNDARY_UNKNOWN" for i in state.diagnostics)
    step = d.process(
        "Книгу, которую Иван вчера купил.",
        Turn("r", "B", "A", reply_to="q", time_anchor="2026-12-14T12:00:00+03:00"),
    )[-1]
    state, report = commit_answer(d, step, store, binding, release, NativeSelector())
    (root,) = report.node_refs
    (usage,) = store.ledger.data["usage_links"].values()
    assert store.ledger.f_visible() == {root} and usage["parent_ref"] == root
    assert usage["node_ref"] != root and usage["kind"] == "NOMINAL"
    assert usage["host_ref"] == store.ledger.data["nodes"][root]["actants"]["OBJECT"]
    assert usage["content_time"]["region"]["lo"] == 1797109200


def test_ellipsis_reuses_only_licensed_predicate(tmp_path):
    from ah.incremental.ir_compiler import commit_ellipsis

    store, binding, release = native_fixture(tmp_path / "ledger")
    d = Driver()
    text = "Иван читает книгу. А Мария — журнал."
    first, second = [s for s in d.process(text, Turn("s")) if s.boundary]
    _, before = commit_frontier(first, text, store, binding, release, NativeSelector())
    _, after = commit_ellipsis(d, second, store, binding, release, NativeSelector())
    nodes = store.ledger.data["nodes"]
    left, right = (nodes[r.node_refs[0]] for r in (before, after))
    assert left["lexical_lemma"] == right["lexical_lemma"]
    assert set(left["actants"].values()).isdisjoint(right["actants"].values())
    assert after.node_refs[0] in store.ledger.f_visible()
    store.retract_observation(before.observation_id,1,trigger_ref="remove-antecedent", writer=_REVISION)
    assert after.node_refs[0] not in store.ledger.f_visible()
    with pytest.raises(ValueError,match="ELLIPSIS_UNGROUNDED"):
        commit_ellipsis(d,second,store,binding,release,NativeSelector())
    assert not d.process("Мария — тоже.", Turn("u"))[-1].decision.admissible
    assert not d.process("А Анна — книгу.", Turn("v", scope="other"))[-1].decision.recovery


def test_addressed_reply_preserves_each_speakers_reference_frame(tmp_path):
    from ah.incremental.ir_compiler import commit_answer
    from ah.model import Domain

    store, binding, release = native_fixture(tmp_path / "ledger")
    a,b = [store._core.add_entity(Domain.C).uid for _ in range(2)]
    driver = Driver(require_commit=True)
    driver.process("Что ты купил? Что ты читал?", Turn("q", a, b))
    first, second = driver.questions.values()
    for i, (pronoun, expected) in enumerate((("я", b), ("ты", a))):
        reply = Turn(str(i), b, a, reply_to="q", reply_span=second.span)
        step = driver.process(f"Книгу, которую {pronoun} купил.", reply)[-1]
        assert len(driver.questions["q", *second.span].answers) == i
        _,report = commit_answer(driver,step,store,binding,release,NativeSelector())
        root, = report.node_refs
        child, = [u["node_ref"] for u in store.ledger.data["usage_links"].values() if u["parent_ref"] == root]
        assert store.ledger.data["nodes"][root]["actants"]["SUBJECT"] == b
        assert store.ledger.data["nodes"][child]["actants"]["SUBJECT"] == expected
        assert driver.questions["q", *first.span] == first
        assert len(driver.questions["q", *second.span].answers) == i+1


def test_nominal_predicate_preserves_anchors_and_checks_agreement(tmp_path):
    store, binding, release = native_fixture(tmp_path / "ledger")
    name = "Zyxw"
    predicate = "новая система"
    text = f"{name} — это {predicate}."
    step = Driver().process(text, Turn("nominal"))[-1]
    assert step.decision.admissible
    _, report = commit_frontier(step, text, store, binding, release, NativeSelector())
    (root,) = report.node_refs
    node = store.ledger.data["nodes"][root]
    assert node["lexical_surface"] == predicate
    assert set(node["actants"]) == {"SUBJECT"}
    subject = store._store.get_element_any_domain(node["actants"]["SUBJECT"])
    assert subject.properties["name"].value == name
    mismatch = text.replace("новая", "новое")
    assert not Driver().process(mismatch, Turn("mismatch"))[-1].decision.admissible
