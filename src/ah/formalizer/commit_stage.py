"""T5 journals the actual typed plan; T6 admits and applies that same plan."""

from ah.formalizer.write_permissions import _FORMALIZATION
from dataclasses import asdict, dataclass
from .canonical_ledger import digest
from .decision_index import build_index
from .store_interface import (
    CommitDecision,
    MaterializationMarker,
    JournalRecord,
    TerminalOutcome,
)


@dataclass(frozen=True)
class CommitReport:
    admitted_at_head: bool
    applied: bool
    batch_hash: str
    n_ops: int
    terminal: TerminalOutcome
    committed_fragments: tuple[str, ...] = ()


def commit(
    state,
    store,
    *,
    run_id,
    plan_ops=(),
    committed_fragments=(),
    pending=(),
    superseded=False,
):
    index = build_index(state)
    receipt = {"decision_index": index, "decision_index_hash": digest(index)}
    if not plan_ops or not committed_fragments:
        for row in store.scan_unprocessed(0):
            prior = row.payload
            if (
                row.run_id == run_id
                and prior.get("kind") == "RESOLUTION"
                and prior.get("observation_id") == state.source_uid
                and prior.get("version") == state.interpretation_version
                and "decision_index" in prior
            ):
                if not (
                    digest(prior["decision_index"])
                    == prior.get("decision_index_hash")
                    == receipt["decision_index_hash"]
                ):
                    raise ValueError("INTEGRITY_ERROR: changed decision index")
                return CommitReport(False, False, "", 0, TerminalOutcome.RESOLUTION_ONLY)
        store.append_journal(
            "resolution_log",
            JournalRecord(
                "resolution_log",
                run_id,
                {
                    **receipt,
                    "kind": "RESOLUTION",
                    "observation": dict(state.observation, text=state.text),
                    "observation_id": state.source_uid,
                    "version": state.interpretation_version,
                    "outcomes": {k: d.outcome for k, d in state.decisions.items()},
                    "diagnostics": [asdict(d) for d in state.diagnostics],
                    "syntax_trace": state.syntax_trace,
                    "rejections": [asdict(r) for r in state.rejections],
                },
            ),
        )
        return CommitReport(False, False, "", 0, TerminalOutcome.RESOLUTION_ONLY)
    marker = MaterializationMarker(state.source_uid, state.interpretation_version)
    raw = {
        "observation": state.observation,
        "resource_snapshot": state.resource_snapshot,
        "structural_hash": state.structural_hash,
        "ops": [asdict(o) for o in plan_ops],
        "fragments": list(committed_fragments),
        "run_id": run_id,
    }
    bh = digest(raw)
    previous = next(
        (
            r
            for r in store.scan_unprocessed(0)
            if r.payload.get("kind") == "BATCH" and r.payload.get("batch_hash") == bh
        ),
        None,
    )
    prechecks = (
        tuple(previous.payload["decision"].get("precheck_refs", ()))
        if previous
        else store.gate_precheck(bh, plan_ops, run_id=run_id)
        if hasattr(store, "gate_precheck")
        else ()
    )
    D = CommitDecision(
        run_id,
        bh,
        marker,
        digest(raw["ops"]),
        TerminalOutcome.STALE_SUPERSEDED if superseded else TerminalOutcome.APPLIED,
        committed=tuple(committed_fragments),
        precheck_refs=prechecks,
    )
    if previous:
        stored = previous.payload.get("decision_index")
        if stored is not None and (
            digest(stored) != previous.payload["decision_index_hash"]
            or digest(stored) != digest(index)
        ):
            raise ValueError("INTEGRITY_ERROR: changed decision index")
        recorded = dict(previous.payload["decision"])
        recorded["marker"] = MaterializationMarker(**recorded["marker"])
        recorded["outcome"] = TerminalOutcome(recorded["outcome"])
        D = CommitDecision(**recorded)
    else:
        if state.observation.get("text") != state.text:
            receipt["source_text"] = state.text
        decision = asdict(D)
        decision["outcome"] = D.outcome.value
        store.append_journal(
            "observation",
            JournalRecord(
                "observation",
                run_id,
                {
                    **receipt,
                    "kind": "BATCH",
                    "batch_hash": bh,
                    "ops": raw["ops"],
                    "decision": decision,
                    "observation": state.observation,
                    "resource_snapshot": state.resource_snapshot,
                    "syntax_trace": state.syntax_trace,
                    "rejections": [asdict(r) for r in state.rejections],
                },
            ),
            writer=_FORMALIZATION,
        )
    result = store.commit_transaction(plan_ops, marker, D, writer=_FORMALIZATION)
    actual = (
        store.ledger.data["decisions"].get(bh, {}) if hasattr(store, "ledger") else {}
    )
    return CommitReport(
        result.outcome != TerminalOutcome.PENDING_ADMISSION_ORDER,
        result.outcome == TerminalOutcome.APPLIED and not result.idempotent_noop,
        bh,
        len(plan_ops),
        result.outcome,
        tuple(actual.get("committed", ())),
    )
