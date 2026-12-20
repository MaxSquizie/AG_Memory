from dataclasses import replace

from ah.formalizer.commit_stage import commit
from ah.formalizer.decision_index import build_index
from ah.formalizer.oracle import (
    CrashPoint,
    Expected,
    OracleCase,
    RawInput,
    StateDelta,
    canonical_hash,
    run_case,
)
from ah.formalizer.state import Decision, FormalizationState
from ah.incremental.diagnostics import ParseIssue, issue
from tests.incremental.test_knowledge_atomicity import _temporal_constraint
from tests.incremental.test_knowledge_write import open_store, plan, journal_plan
from ah.formalizer.write_permissions import _FORMALIZATION


def test_parse_causes_and_slot_outcomes_survive_restart(tmp_path):
    source = ("source", 0, 2)
    pending = issue("PENDING_CONTROL", source)
    assert isinstance(pending, ParseIssue) and pending.phase == "PENDING"
    end = issue("PENDING_CONTROL", source, terminal=True)
    assert end.subcode == "END_OF_TEXT" and end.grounds == ("PENDING_CONTROL",)
    for reason in ("RULE_GAP", "AMBIGUOUS", "CONFLICT", "PROPOSAL_BUDGET"):
        problem = issue(reason, source)
        assert problem.blocks_frontier and (problem.subcode or problem.code) == reason
    state = FormalizationState.new("Он")
    state.close_structures()
    state.decisions["x"] = Decision("role", "f", ("a", "b"), outcome="UNRESOLVED")
    state.decisions["y"] = Decision("sense", "f", ("a",), outcome="COMPUTATION_LIMIT")
    state.reject(
        "c",
        "TD",
        "disagreement",
        rule_id="agreement",
        observed_features={"number": "plural"},
    )
    state.complete_t4()
    path = tmp_path / "store"
    commit(state, open_store(path), run_id="case")
    ids = build_index(state)["aliases"]
    store = open_store(path)
    result = store.read_decision(ids["x"]["decision_id"])
    assert result["coverage"]["level"] == "NONE"
    assert result["version_state"] == "SEALED"
    assert result["decision"]["machine_state"] == "PROVISIONAL"
    assert result["decision"]["unresolved_reason"] == "AMBIGUOUS"
    assert result["rejections"][0]["rule_id"] == "agreement"
    assert result["rejections"][0]["observed_features"] == {"number": "plural"}
    frozen = result["decisions"][ids["y"]["decision_id"]]
    assert frozen["machine_state"] == "FROZEN"
    assert frozen["unresolved_reason"] == "COMPUTATION_LIMIT"


def test_alternatives_share_prohibitions_and_no_write_requirement():
    expected = Expected(
        alternatives=(Expected(candidate_ids=("a",)), Expected(candidate_ids=("b",))),
        forbidden_assertions=("c",),
        surviving_ids=("a", "b"),
    )
    case = OracleCase("empty", RawInput("x"), expected, state_delta=StateDelta())
    actual = dict(
        candidate_ids=["b"],
        assertions=[],
        stage_candidates=[("T2", ["b"])],
        state_objects=[],
        temporal_objects=[],
        journal=[],
    )
    assert run_case(case, lambda _: actual).passed
    for change in (
        dict(assertions=["c"]),
        dict(candidate_ids=["a", "b"]),
        dict(state_objects=[{}]),
        dict(temporal_objects=[{}]),
        dict(journal=[("observation", "BATCH", "")]),
    ):
        assert not run_case(case, lambda _: actual | change).passed
    lost = run_case(
        case, lambda _: actual | dict(stage_candidates=[("T2", []), ("T3", ["b"])])
    )
    assert not lost.passed and "T2" in lost.failures[0]
    del actual["journal"]
    assert not run_case(case, lambda _: actual).passed


def test_resume_from_durable_batch(tmp_path):
    ops = plan("one") + (_temporal_constraint("one"),)
    path = tmp_path / "recovered"

    def prepare(store):
        return journal_plan(
            store,
            ops,
            run_id="run",
            observation_id="one",
            version=1,
            batch_hash="batch",
        )

    def observe(store):
        return dict(
            state_objects=list(store.ledger.data["supports"].values()),
            temporal_objects=list(store.ledger.data["assertions"].values()),
            journal=[
                (r.channel, r.payload["kind"], "") for r in store.scan_unprocessed()
            ],
            markers=store.ledger.data["markers"],
            visible=sorted(store.ledger.f_visible()),
        )

    def uninterrupted(_):
        store = open_store(tmp_path / "continuous")
        decision = prepare(store)
        store.commit_transaction(ops, decision.marker, decision, writer=_FORMALIZATION)
        return observe(store)

    def interrupt(case, after):
        store = open_store(path)
        prepare(store)
        tail = store.scan_unprocessed()[-1].payload
        return dict(
            stop_after=tail["kind"],
            snapshot=observe(store),
            tail=tail,
            markers=store.ledger.data["markers"],
        )

    def recover(case, stopped):
        store = open_store(path)
        store.recover_from_head()
        final = observe(store)
        return final, dict(
            final, journal=final["journal"][len(stopped["snapshot"]["journal"]) :]
        )

    case = OracleCase("resume", RawInput("x"))
    baseline = uninterrupted(None)
    assert baseline["visible"] and len(baseline["temporal_objects"]) == 1
    delta = StateDelta(
        tuple(map(canonical_hash, baseline["state_objects"])),
        tuple(map(canonical_hash, baseline["temporal_objects"])),
        tuple(baseline["journal"][2:]),
    )
    point = CrashPoint("BATCH", markers={}, recovery_delta=delta)
    case = replace(case, crash_points=(point,))
    report = run_case(case, lambda _: baseline, interrupt=interrupt, recover=recover)
    assert report.passed, report.failures
    assert not run_case(case, lambda _: baseline).passed


def test_mixed_coverage_and_publication_are_independent():
    from ah.formalizer.processing import publication
    from ah.formalizer.state import FrameCandidate

    state = FormalizationState.new("А. Б.")
    state.close_structures()
    for fid, outcome in (("first", "RESOLVED"), ("second", "UNRESOLVED")):
        spec = {"sense_kind": "OPEN_LEXICAL", "roles": {"x": "SURFACE_ARG"}}
        state.frames.append(
            FrameCandidate(
                fid,
                "FLAT",
                fid,
                (),
                predicate_token_ref=fid,
                semantic={"candidate_specs": {"a": spec}},
            )
        )
        state.decisions[fid + "|predicate_value"] = Decision(
            "predicate_value",
            fid,
            ("a",),
            selected=("a",) if fid == "first" else (),
            outcome=outcome,
        )
    state.observation["partial_compositions"] = [{"frame": "second"}]
    state.complete_t4()
    assert state.machine_state == "RESOLVED"
    index = build_index(state, ("first",))
    assert index["coverage"]["level"] == "PARTIAL"
    assert index["coverage"]["surface_role_count"] == 1
    assert index["version_state"] == "JOURNALED"
    publication(
        index,
        "batch",
        {"observations": {}, "decisions": {"batch": {"committed": ["first"]}}},
    )
    assert index["version_state"] == "COMMITTED"
    assert sorted(d["machine_state"] for d in index["decisions"].values()) == [
        "COMMITTED",
        "PROVISIONAL",
    ]


def test_recovery_mismatch_names_operation_and_effect():
    case = OracleCase("changed", RawInput("x"), crash_points=(CrashPoint("BATCH"),))
    report = run_case(
        case,
        lambda _: {"visible": ["node"]},
        interrupt=lambda case, op: dict(
            stop_after=op, snapshot={}, tail=[], markers={}
        ),
        recover=lambda case, stopped: ({"visible": []}, {}),
    )
    assert report.failures == ["after BATCH: visible differs after recovery"]
    assert report.checkpoints[0]["tail_hash"] == canonical_hash([])


def test_previous_index_replays_without_losing_integrity_checks():
    import pytest
    from ah.formalizer.decision_index import verify_replay
    from ah.formalizer.canonical_ledger import digest

    old = {"decisions": {"a": {"selected_ids": ["one"]}}}
    payload = dict(decision_index=old, decision_index_hash=digest(old))
    slot = dict(selected_ids=["one"], machine_state="JOURNALED")
    current = dict(index_version=2, decisions={"a": slot}, version_state="JOURNALED")
    verify_replay(payload, current)
    slot["selected_ids"] = ["two"]
    with pytest.raises(ValueError, match="INTEGRITY_ERROR"):
        verify_replay(payload, current)
