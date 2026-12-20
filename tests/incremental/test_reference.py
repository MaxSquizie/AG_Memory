from ah.formalizer.write_permissions import _REVISION
from copy import deepcopy

import pytest

from ah.formalizer.canonical_ledger import digest
from ah.formalizer.coreference import freeze_context
from ah.incremental.driver import Driver, Turn
from ah.incremental.ir_compiler import commit_frontier
from ah.incremental.reference import WorkingSet, merged_into
from ah.config import IgnitionSettings, PlasticitySettings, WorkspaceSettings
from ah.ignition import IgnitionEngine
from tools.formalizer_v7_test_support import NativeSelector, native_fixture, sign_test_release


def with_coreference(release):
    manifest = deepcopy(release.manifest)
    policy = {"window_size": 128, "hard_features": ["gender", "number"], "ranking_criteria": ["EXPLICIT_REF"],
              "tie_policy": "KEEP_ALL", "event_anaphora_rules": []}
    manifest["entries"].append({"kind": "CorefPolicy", "version": "test-v1", "schema_version": "v7",
                                "dependency_versions": {}, "entries": [policy]})
    manifest["dependency_versions"]["CorefPolicy"] = "test-v1"
    manifest["coverage_report"]["units_by_kind"]["CorefPolicy"] = 1
    manifest["coverage_report"]["resource_content_sha256"] = digest({k: manifest[k] for k in
        ("kind", "version", "schema_version", "entries", "dependency_versions")})
    release, _ = sign_test_release(manifest)
    return release


def test_addressed_read_past_128_is_replayable_and_does_not_decide_identity(tmp_path, complete_clause):
    store, binding, release = native_fixture(tmp_path / "ledger")
    release = with_coreference(release)
    source = "Иван спит."
    step = complete_clause().process(source, Turn("old"))[-1]
    _, report = commit_frontier(step, source, store, binding, release, NativeSelector())
    entity = store.ledger.data["nodes"][report.node_refs[0]]["actants"]["SUBJECT"]
    tags = [[f"other:{i}", 1] for i in range(128)]
    for tag in tags:
        assert binding.acquire(tag[0], *tag, snapshot_data={"text": "open"})
    tags.append([report.observation_id, 1])
    with pytest.raises(ValueError, match="COREF_WINDOW_LIMIT"):
        freeze_context(store, release, tags)
    ignition = IgnitionEngine(store._core, IgnitionSettings(event_transfer=0, plasticity=PlasticitySettings(enabled=False)), WorkspaceSettings(.02))
    ignition.seed(store._core.ref(entity), .8)
    text = "Он читает."
    target = complete_clause().process(text, Turn("target"))[-1]
    parent = WorkingSet(store, release, ignition, "attention", tags)
    origin = parent.reader
    parent.reader = origin.fork("reading")
    candidates, receipts = parent.candidates(target, text, 0)
    assert [c.target for c in candidates] == [entity] and receipts
    parent.reader = origin.fork("reading")
    assert parent.candidates(target, text, 0) == (candidates, receipts)
    parent.reader = origin.fork("unbound")
    assert parent.resolve(target, text, 0, None)[0] == ()
    from ah.formalizer.v7_pipeline import _observation, interpret_full
    from ah.formalizer.selection_protocol import load_decision_schema
    from ah.incremental.ir_compiler import FrontierGrammar
    raw = {"coreference_sources":tags,"source_id":"target"}
    with pytest.raises(ValueError,match="COREF_SOURCE_INVALID"):
        _observation(text,version=1,raw_input=raw)
    _, result = interpret_full(text[:-1],load_decision_schema(),NativeSelector(),store,binding,
                               release=release,grammar=FrontierGrammar(target),raw_input=raw)
    snapshot = binding.input_snapshot(result.observation_id,1)
    assert result.applied and snapshot["coreference_sources"]==tags
    assert entity in {row["entity_ref"] for row in snapshot["coreference_context"]}
    assert store.ledger.data["nodes"][result.node_refs[0]]["actants"]["SUBJECT"]!=entity


def test_x_revision_preserves_history_and_loses_projection_on_retraction(tmp_path):
    store, binding, release = native_fixture(tmp_path / "ledger")
    text = "Он купил книгу."
    step = Driver().process(text, Turn("x"))[-1]
    _, original = commit_frontier(step, text, store, binding, release, NativeSelector())
    root, = original.node_refs
    x = store.ledger.data["nodes"][root]["actants"]["SUBJECT"]
    assert merged_into(store, x) is None
    for version, person in enumerate(("Иван", "Пётр"), 2):
        claim = person + " спит."
        subject = Driver().process(claim, Turn(person))[-1]
        _, identified = commit_frontier(subject, claim, store, binding, release, NativeSelector())
        uid, = identified.node_refs
        identity = store.ledger.data["nodes"][uid]["actants"]["SUBJECT"]
        grounds = tuple(s for s in store.ledger.paths() if store.ledger.data["supports"][s]["conclusion_ref"] == uid)
        _, revised = commit_frontier(step, text, store, binding, release, NativeSelector(), version=version,
                                     references=((0, identity, grounds),), trigger=f"correction:{version}")
        assert revised.applied and merged_into(store, x) == identity
        assert root not in store.ledger.f_visible()
        assert store.ledger.data["nodes"][root]["actants"]["SUBJECT"] == x
        root_current, = revised.node_refs
        assert store.ledger.data["nodes"][root_current]["actants"]["OBJECT"] == store.ledger.data["nodes"][root]["actants"]["OBJECT"]
    store.retract_observation(identified.observation_id, 1, trigger_ref="withdraw", writer=_REVISION)
    assert merged_into(store, x) is None and root_current not in store.ledger.f_visible()


def test_same_features_do_not_collapse_nonreflexive_coarguments(tmp_path):
    from unittest.mock import Mock

    store, binding, release = native_fixture(tmp_path / "ledger")
    text = "Он видел его."
    selector = Mock()
    selector.select.return_value = "?"
    assert not Driver(selector).process(text, Turn("pending"))[-1].decision.admissible
    selector.select.return_value = "1"
    step = Driver(selector).process(text, Turn("roles"))[-1]
    assert step.decision.reading.morphology[2].lemma == step.decision.reading.morphology[0].lemma
    _, report = commit_frontier(step, text, store, binding, release, NativeSelector())
    root, = report.node_refs
    args = store.ledger.data["nodes"][root]["actants"]
    assert args["SUBJECT"] != args["OBJECT"]
    for uid in args.values():
        assert store._store.get_element_any_domain(uid).meta["referential_placeholder"]


def test_direct_mentions_and_confirmed_short_names_survive_case_changes(tmp_path):
    from ah.incremental.reference import reference_sites

    class Select:
        def select_probe(self, text, probe):
            if probe.slot == "designation":
                return "1"
            if probe.slot == "relation" and "nsubj" in probe.options:
                return str(probe.options.index("nsubj") + 1)
            return "?"

    store, binding, release = native_fixture(tmp_path / "ledger")
    release = with_coreference(release)
    selector = Select()
    tags = []
    subjects = []
    for i, subject in enumerate(("Иван", "Двигатель", "Zorpa", "МГУ", "Московский государственный университет (мгу)")):
        text = f"Если {subject} работает, Пётр откроет Zorpa." if i == 3 else subject + " работает."
        step = Driver(selector).process(text, Turn(str(i)))[-1]
        _, report = commit_frontier(step, text, store, binding, release, NativeSelector())
        (root,) = report.node_refs
        nodes = store.ledger.data["nodes"]
        if i == 3:
            condition = root
            assert nodes[root]["function_id"] == "IMPLIES"
            left, right = nodes[root]["operands"]
            subjects.append(nodes[left]["actants"]["SUBJECT"])
        else:
            subjects.append(nodes[root]["actants"]["SUBJECT"])
        tags.append((report.observation_id, 1))

    def candidates(surface):
        text = surface + " работает."
        step = Driver(selector).process(text, Turn("next"))[-1]
        assert list(reference_sites(step.decision.reading)) == [0]
        ignition = IgnitionEngine(store._core, IgnitionSettings(event_transfer=0, plasticity=PlasticitySettings(enabled=False)), WorkspaceSettings(.02))
        for entity in subjects:
            ignition.seed(store._core.ref(entity), .8)
        ws = WorkingSet(store, release, ignition, surface + str(len(store.ledger.paths())), tags, snapshots=binding)
        origin = ws.reader
        ws.reader = origin.fork("candidates")
        options, _ = ws.candidates(step, text, 0)
        ws.reader = origin.fork("uncertain")
        selected, _, probe = ws.resolve(step, text, 0, selector)
        assert not selected and probe.responses == ("?",)
        return {option.target for option in options}

    for i, subject in enumerate(("Иван", "Двигатель", "Zorpa")):
        assert candidates(subject) == candidates(subject.upper()) == {subjects[i]}
    assert subjects[3] != subjects[4]
    assert candidates("МГУ") == set(subjects[3:])
    store.retract_observation(*tags[4], trigger_ref="withdraw", writer=_REVISION)
    store.recover_from_head()
    assert candidates("МГУ") == {subjects[3]}
    visible = store.ledger.f_visible()
    assert condition in visible and not {left, right} & visible
    assert store.ledger.data["nodes"][left]["actants"]["SUBJECT"] == subjects[3]
