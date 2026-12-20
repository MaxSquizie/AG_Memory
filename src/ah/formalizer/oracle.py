# -*- coding: utf-8 -*-
"""Machine-readable acceptance oracle (V7 §11.2 / WP1.6, cross-cutting WC1).

An OracleCase is a versioned artifact SEPARATE from the implementation. This module is the harness
skeleton: the case schema plus the five comparison rules of §11.2 as pure functions, and ``run_case``
which drives an injected runner (the pipeline) and applies whichever expected fields are present.

Comparison rules (§11.2):
  (1) candidate/decision ids — exact equality of SORTED SETS;
  (2) diagnostics — multiset equality on (code, location);
  (3) forbidden conclusions — ABSENCE in final AH + IR + terminal journal records;
  (4) state delta — structural comparison by CANONICAL-SERIALIZATION HASH (§1.3), never textual;
  (5) replay — identical reproducible input + canonical_run_id -> identical output; a new run_id of the
      same version is investigation-only; budget outcomes are compared only when a StageTimingLog exists.

The full A01–A39 / DR1–DR31 matrix is filled in at G3/G4; this skeleton proves the machinery and gates
the P1-applicable subset that the current T0–T4 prototype can already produce.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field


# --------------------------------------------------------------------------- #
# Schema (no data) — §11.2
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class RawInput:
    text: str
    source_id: str = "src"
    revision: int = 0
    range_: tuple[int, int] | None = None


@dataclass(frozen=True)
class InitialState:
    ah: str = "EMPTY"  # EMPTY | snapshot_hash
    temporal_ledger: str = "EMPTY"
    journal_tail: str = "EMPTY"
    interpretation_run_binding: str | None = None


@dataclass(frozen=True)
class ResourceSnapshot:
    snapshot_id: str = ""
    resources: tuple[tuple[str, str, str], ...] = ()  # (kind, version, sha256)
    context_version: int = 0


@dataclass(frozen=True)
class ProviderMode:
    kind: str  # FAKE | PROVIDER
    script_ref: str | None = None  # FAKE
    model_key: str | None = None  # PROVIDER
    params_hash: str | None = None
    run_id: str | None = None
    replay: bool = False


@dataclass(frozen=True)
class Expected:
    candidate_ids: tuple[str, ...] = ()
    decision_ids: tuple[str, ...] = ()
    coverage_status: str | None = None  # FULL_CANONICAL|OPEN_LEXICAL|PARTIAL|NONE
    covered_spans: tuple[str, ...] = ()
    unresolved_spans: tuple[str, ...] = ()
    surface_role_count: int | None = None
    first_lost_stage: str | None = (
        None  # null when the gold-compatible candidate survives to seal
    )
    diagnostics: tuple[tuple[str, str], ...] = ()  # multiset of (code, location)
    forbidden_conclusions: tuple[str, ...] = ()
    required_conclusions: tuple[str, ...] = ()
    forbidden_assertions: tuple[str, ...] = ()
    forbidden_aliases: tuple[str, ...] = ()
    open_keys: tuple[str, ...] | None = None
    slot_traces: dict | None = None
    alternatives: tuple[Expected, ...] = ()
    surviving_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class StateDelta:
    ah: tuple[str, ...] = ()  # canonical-serialization hashes (§1.3), not text
    temporal_ledger: tuple[str, ...] = ()
    journal: tuple[tuple[str, str, str], ...] = ()  # (channel, kind, terminal_status)


@dataclass(frozen=True)
class CrashPoint:
    stop_after: str
    snapshot_hash: str | None = None
    tail_hash: str | None = None
    markers: dict | None = None
    recovery_delta: StateDelta | None = None


@dataclass(frozen=True)
class OracleCase:
    case_id: str  # A01..A39 | DR1..DR31
    raw_input: RawInput
    expected: Expected = field(default_factory=Expected)
    initial_state: InitialState = field(default_factory=InitialState)
    resource_snapshot: ResourceSnapshot = field(default_factory=ResourceSnapshot)
    provider_mode: ProviderMode = field(
        default_factory=lambda: ProviderMode(kind="FAKE")
    )
    timing_log_hash: str | None = (
        None  # required for budget outcomes; else excluded from the guarantee
    )
    state_delta: StateDelta | None = None
    crash_points: tuple[CrashPoint, ...] = ()
    timing_log: tuple[dict, ...] = ()


# --------------------------------------------------------------------------- #
# Comparison rules (pure) — §11.2
# --------------------------------------------------------------------------- #
def canonical_hash(obj) -> str:
    """§1.3 — deterministic sha256 of a canonical JSON serialization (sorted keys, no whitespace).

    State-delta and replay comparison are STRUCTURAL via this hash, never textual."""
    blob = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def compare_id_sets(expected: tuple[str, ...], actual) -> list[str]:
    """Rule (1): exact equality of sorted sets. Returns a human-readable diff list (empty = pass)."""
    e, a = set(expected), set(actual)
    diffs = []
    if missing := e - a:
        diffs.append(f"missing {sorted(missing)}")
    if extra := a - e:
        diffs.append(f"unexpected {sorted(extra)}")
    return diffs


def compare_diagnostics_multiset(expected, actual) -> list[str]:
    """Rule (2): multiset equality on (code, location)."""
    ce, ca = Counter(tuple(x) for x in expected), Counter(tuple(x) for x in actual)
    diffs = []
    if missing := ce - ca:
        diffs.append(f"missing {dict(missing)}")
    if extra := ca - ce:
        diffs.append(f"unexpected {dict(extra)}")
    return diffs


def check_forbidden_conclusions(forbidden, final_texts) -> list[str]:
    """Rule (3): every forbidden expression must be ABSENT from the final AH + IR + terminal journal."""
    joined = "\n".join(final_texts)
    return [f for f in forbidden if f in joined]


def compare_state_delta(expected_hashes: tuple[str, ...], actual_objs) -> list[str]:
    """Rule (4): structural comparison by canonical hash of each actual object vs the expected set."""
    e = set(expected_hashes)
    a = {canonical_hash(o) for o in actual_objs}
    diffs = []
    if missing := e - a:
        diffs.append(f"missing hashes {sorted(missing)}")
    if extra := a - e:
        diffs.append(f"unexpected hashes {sorted(extra)}")
    return diffs


def replay_identical(out_a, out_b) -> bool:
    """Rule (5): identical reproducible input + canonical_run_id -> identical output."""
    return canonical_hash(out_a) == canonical_hash(out_b)


# --------------------------------------------------------------------------- #
# Runner integration
# --------------------------------------------------------------------------- #
@dataclass
class CaseReport:
    case_id: str
    passed: bool
    failures: list[str] = field(default_factory=list)

    checkpoints: list[dict] = field(default_factory=list)

    def __str__(self):  # pragma: no cover - convenience
        return (
            f"{self.case_id}: {'PASS' if self.passed else 'FAIL'} {self.failures or ''}"
        )


def _delta(expected, actual):
    failures = []
    for name, hashes in (
        ("state_objects", expected.ah),
        ("temporal_objects", expected.temporal_ledger),
    ):
        if name not in actual:
            failures.append(f"{name}: missing delta")
        else:
            if len(actual[name]) != len(hashes):
                failures.append(f"{name}: unexpected number of changes")
            failures.extend(
                f"{name}: {d}" for d in compare_state_delta(hashes, actual[name])
            )
    if "journal" not in actual or not replay_identical(
        expected.journal, actual["journal"]
    ):
        failures.append("journal: missing or different ordered entries")
    return failures


def _check(exp, actual):
    failures = []
    for field_name in (
        "candidate_ids",
        "decision_ids",
        "covered_spans",
        "unresolved_spans",
        "open_keys",
    ):
        values = getattr(exp, field_name)
        if values or (field_name == "open_keys" and values is not None):
            label = {"candidate_ids": "candidates", "decision_ids": "decisions"}.get(
                field_name, field_name
            )
            if field_name not in actual:
                failures.append(f"{label}: missing")
            else:
                failures.extend(
                    f"{label}: {d}" for d in compare_id_sets(values, actual[field_name])
                )
    for name in ("coverage_status", "surface_role_count", "slot_traces"):
        value = getattr(exp, name)
        if value is not None and not replay_identical(value, actual.get(name)):
            failures.append(f"{name}: expected {value} got {actual.get(name)}")
    if exp.diagnostics:
        failures.extend(
            f"diagnostics: {d}"
            for d in compare_diagnostics_multiset(
                exp.diagnostics, actual.get("diagnostics", ())
            )
        )
    if exp.required_conclusions or exp.forbidden_conclusions:
        if "final_texts" not in actual:
            failures.append("final_texts: missing")
        texts = actual.get("final_texts", ())
        for item in check_forbidden_conclusions(exp.forbidden_conclusions, texts):
            failures.append(f"forbidden conclusion present: {item!r}")
        for item in exp.required_conclusions:
            if item not in texts:
                failures.append(f"missing conclusion: {item!r}")
    for key, banned in (
        ("assertions", exp.forbidden_assertions),
        ("aliases", exp.forbidden_aliases),
    ):
        if banned and (key not in actual or set(banned).intersection(actual[key])):
            failures.append(f"{key}: missing evidence or forbidden entry")
    if exp.surviving_ids:
        trace = actual.get("stage_candidates")
        if not trace:
            failures.append("stage_candidates: missing")
        else:
            lost = next(
                (
                    stage
                    for stage, ids in trace
                    if not set(exp.surviving_ids).intersection(ids)
                ),
                None,
            )
            if lost != exp.first_lost_stage:
                failures.append(
                    f"first_lost_stage: expected {exp.first_lost_stage} got {lost}"
                )
    elif (
        exp.first_lost_stage is not None
        and actual.get("first_lost_stage") != exp.first_lost_stage
    ):
        failures.append(
            f"first_lost_stage: expected {exp.first_lost_stage} got {actual.get('first_lost_stage')}"
        )
    if exp.alternatives:
        options = [_check(option, actual) for option in exp.alternatives]
        if all(options):
            failures.append(f"no matching alternative: {options}")
    return failures


def run_case(case: OracleCase, runner, *, interrupt=None, recover=None) -> CaseReport:
    actual = runner(case.raw_input) or {}
    failures = _check(case.expected, actual)
    if case.state_delta is not None:
        failures.extend(_delta(case.state_delta, actual))
    checkpoints = []
    if case.timing_log_hash and canonical_hash(case.timing_log) != case.timing_log_hash:
        failures.append("timing_log: mismatch")
    for point in case.crash_points:
        prefix = f"after {point.stop_after}: "
        if not point.stop_after or not interrupt or not recover:
            failures.append(prefix + "missing recovery scenario")
            continue
        stopped = interrupt(case, point.stop_after)
        if stopped.get("stop_after") != point.stop_after:
            failures.append(prefix + "operation not reached")
            continue
        record = {"stop_after": point.stop_after}
        checkpoints.append(record)
        for key in ("snapshot", "tail", "markers"):
            if key not in stopped:
                failures.append(prefix + "missing " + key)
                continue
            value = stopped[key]
            if key != "markers":
                key += "_hash"
                value = canonical_hash(value)
            record[key] = value
            expected = getattr(point, key)
            if expected is not None and not replay_identical(value, expected):
                failures.append(prefix + key + " mismatch")
        resumed, delta = recover(case, stopped)
        record["recovery_delta"] = delta
        for key in sorted(set(actual) | set(resumed)):
            if (
                key not in actual
                or key not in resumed
                or not replay_identical(actual[key], resumed[key])
            ):
                failures.append(prefix + key + " differs after recovery")
        if point.recovery_delta is not None:
            failures.extend(prefix + d for d in _delta(point.recovery_delta, delta))
    return CaseReport(
        case_id=case.case_id,
        passed=not failures,
        failures=failures,
        checkpoints=checkpoints,
    )
