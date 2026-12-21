from dataclasses import asdict, is_dataclass
from enum import Enum

from .addressing import candidate_id, canonical, decision_id, source_tag
from .canonical_ledger import digest
from .support_som import FACT_GROUNDS


def _record(value):
    if is_dataclass(value):
        return _record(asdict(value))
    if isinstance(value, Enum):
        return _record(value.value)
    if isinstance(value, dict):
        if any(not isinstance(k, str) for k in value):
            raise ValueError("NON_STRING_RECORD_KEY")
        return {k: _record(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_record(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted(map(_record, value), key=canonical)
    return value


def _put(table, key, row):
    if table.setdefault(key, row) != row:
        raise ValueError("INTEGRITY_ERROR: inconsistent decision index")


def probe_record(tag, probe):
    item = _record(probe)
    site = {k: item[k] for k in ("source", "span", "slot", "question", "version")}
    values = []
    for option in item["options"]:
        key = candidate_id(
            tag, "PROBE_OPTION", [item["span"]], item["slot"], [site, option]
        )
        values.append(dict(candidate_id=key, label=option))
    ref = decision_id(tag, site, [v["candidate_id"] for v in values])
    selected = []
    answer = item["responses"][-1] if item.get("responses") else None
    if item["effect"].startswith("selected=") or " → " in item["effect"]:
        choice = int(item["effect"].split("=")[1]) if item["effect"].startswith("selected=") else int(answer)
        if not 1 <= choice <= len(values):
            raise ValueError("INVALID_PROBE_CHOICE")
        selected.append(values[choice - 1]["candidate_id"])
    return dict(
        decision_id=ref,
        candidates=values,
        selected_ids=selected,
        rejected_ids=[v["candidate_id"] for v in values] if item["effect"] == "rejected" else [],
        receipt=item,
        receipt_ref="probe:" + digest([tag, item]),
        source_tag=list(tag),
    )


def build_index(state, fragments=()):
    from .processing import coverage, fragment_map, slot_status

    owners = fragment_map(state)
    tag = source_tag(state.source_uid, state.interpretation_version)
    obs = state.observation
    start, end = obs.get("range", (0, len(state.text)))
    evidence = obs.get("frontier_evidence", {})
    source = dict(
        source_id=obs.get("source_id", tag[0]),
        source_revision=obs.get("source_revision", 1),
        source_tag=list(tag),
        span=[start, end],
    )
    probes = [
        probe_record(tag, item)
        for item in (*evidence.get("probes", ()), *obs.get("reference_probes", ()))
    ]
    frames, variants, decisions, aliases = {}, {}, {}, {}
    composite = any(
        k in obs for k in ("dialogue_ground", "ellipsis_ground", "completion")
    )
    for frame in state.frames:
        left, right = frame.source_range
        spans = (
            [[start + left, start + right]]
            if not composite and 0 <= left < right <= end - start
            else [[start, end]]
        )
        rules = list(frame.provenance.pattern_ids) or [frame.construction or frame.kind]
        payload = _record(
            dict(
                predicate=frame.predicate_token_ref,
                arguments=frame.argument_token_refs,
                participants=frame.participants,
                roles=frame.semantic.get("proposed_roles", {}),
                construction=frame.construction,
                attachment=frame.attachment,
                forms=evidence.get("forms", []),
                regions=evidence.get("regions", []),
                senses=evidence.get("senses", {}),
                arcs=evidence.get("arcs", []),
                scope=evidence.get("scope"),
            )
        )
        key = candidate_id(tag, frame.kind, spans, rules, payload)
        _put(
            variants,
            key,
            dict(
                kind=frame.kind,
                payload=payload,
                spans=spans,
                pattern_ids=rules,
                producer_stage="T2",
                transform_chain=["TokenEvidence", "FrameCandidate"],
                parent_candidate_ids=[],
                resource_versions=_record(frame.provenance.resource_versions),
            ),
        )
        _put(frames, frame.frame_id, (key, frame))
    for local, choice in state.decisions.items():
        parent, frame = frames.get(choice.frame_id, (None, None))
        spans = variants[parent]["spans"] if parent else [[start, end]]
        slot = [parent or choice.frame_id, choice.slot_id]
        specs = frame.semantic.get("candidate_specs", {}) if frame else {}
        rules = list(choice.provenance.pattern_ids) or [choice.slot_id]
        ids = {}
        for label in choice.candidates:
            spec = specs.get(label)
            value = _record(
                {k: v for k, v in spec.items() if k != "candidate_id"}
                if spec
                else label
            )
            payload = dict(slot=slot, value=value)
            cid = candidate_id(tag, "SLOT_VALUE", spans, rules, payload)
            _put(
                variants,
                cid,
                dict(
                    kind="SLOT_VALUE",
                    payload=payload,
                    spans=spans,
                    pattern_ids=rules,
                    parent_candidate_ids=[parent] if parent else [],
                    producer_stage="T3",
                    transform_chain=["FrameCandidate", "SlotValue"]
                    if parent
                    else ["SlotValue"],
                    resource_versions=_record(choice.provenance.resource_versions),
                ),
            )
            ids[label] = cid
        key = decision_id(tag, slot, ids.values())
        if any(k not in ids for k in choice.selected):
            raise ValueError("INTEGRITY_ERROR: selected value outside candidate domain")
        selected = [ids[k] for k in choice.selected]
        grounds = [
            dict(**asdict(g), value_candidate_id=ids.get(g.value))
            for g in choice.grounds
        ]
        machine, reason = slot_status(choice, state.diagnostics)
        refs = sorted(
            set(
                owners.get(choice.frame_id.removesuffix("|" + choice.slot_id), ())
            ).intersection(fragments)
        )
        if refs and machine == "RESOLVED_LOCAL":
            machine = "JOURNALED"
        _put(
            decisions,
            key,
            dict(
                slot=slot,
                candidate_ids=sorted(set(ids.values())),
                selected_ids=selected,
                outcome=choice.outcome,
                machine_state=machine,
                unresolved_reason=reason,
                search_complete=choice.search_complete,
                fragment_refs=refs,
                truth_grounds=[g for g in grounds if g["type"] in FACT_GROUNDS],
                interpretation_grounds=[
                    g for g in grounds if g["type"] not in FACT_GROUNDS
                ],
                provider_call_refs=sorted(
                    {
                        ref
                        for trace in choice.source_traces
                        for ref in getattr(trace, "provider_call_refs", ())
                    }
                ),
                source_traces=_record(choice.source_traces),
                history=_record(choice.history),
                prompt=choice.last_prompt,
                response=choice.raw_response,
            ),
        )
        aliases[local] = dict(decision_id=key, candidates=ids)
    return dict(
        source=source,
        text_hash=digest(state.text),
        index_version=2,
        coverage=_record(coverage(state)),
        version_state="JOURNALED" if fragments else "SEALED",
        rejections=_record(state.rejections),
        diagnostics=_record(state.diagnostics),
        frames={k: v[0] for k, v in frames.items()},
        candidates=variants,
        decisions=decisions,
        aliases=aliases,
        probes=probes,
        context_reads=_record(state.context_reads),
        context_receipts=_record(obs.get("context_receipts", [])),
        origins={
            k: obs[k]
            for k in ("dialogue_ground", "ellipsis_ground", "completion")
            if k in obs
        },
    )


def verify_replay(payload, current):
    stored = payload["decision_index"]
    if digest(stored) != payload.get("decision_index_hash"):
        raise ValueError("INTEGRITY_ERROR: damaged decision index")
    if "index_version" not in stored:
        extra = {
            "index_version",
            "coverage",
            "version_state",
            "rejections",
            "diagnostics",
        }
        current = {k: v for k, v in current.items() if k not in extra}
        fields = {
            "machine_state",
            "unresolved_reason",
            "search_complete",
            "fragment_refs",
        }
        current["decisions"] = {
            key: {k: v for k, v in slot.items() if k not in fields}
            for key, slot in current["decisions"].items()
        }
    if digest(stored) != digest(current):
        raise ValueError("INTEGRITY_ERROR: changed decision index")


def read_decision(journal, key, ledger=None):
    result = None
    for row in journal.scan_unprocessed(payload_kinds={"BATCH", "RESOLUTION"}):
        payload = row["payload"]
        index = payload.get("decision_index")
        if not index:
            continue
        decision = index["decisions"].get(key)
        if decision is None:
            decision = next(
                (p for p in index["probes"] if p["decision_id"] == key), None
            )
        if decision is None:
            continue
        text = payload.get("source_text", payload["observation"].get("text"))
        if (
            digest(index) != payload["decision_index_hash"]
            or digest(text) != index["text_hash"]
        ):
            raise ValueError("INTEGRITY_ERROR: damaged decision index")
        if ledger is not None and index.get("index_version") == 2:
            from .processing import publication

            publication(index, payload.get("batch_hash"), ledger)
        record = dict(index, decision=decision, text=text)
        if result is not None and digest(result) != digest(record):
            raise ValueError("INTEGRITY_ERROR: conflicting decision receipts")
        result = record
    if result is not None:
        return result
    for row in journal.scan_unprocessed(payload_kinds={"INCREMENTAL_TURN_V1"}):
        turn = row["payload"]
        for fragment in turn["fragments"]:
            for probe in fragment.get("probe_decisions", ()):
                if probe["decision_id"] != key:
                    continue
                source, start, end = fragment["source"]
                return dict(
                    text=turn["text"][start:end],
                    decision=probe,
                    context_receipts=fragment["receipts"],
                    source=dict(
                        source_id=source,
                        span=[start, end],
                        source_tag=probe["source_tag"],
                        source_revision=turn["turn"].get("source_revision", 1),
                    ),
                )
    return None
