from ah.formalizer.addressing import mention_entity_id
from ah.formalizer.canonical_ledger import digest
from ah.formalizer.discourse_scopes import prepare
from ah.formalizer.seal import structural_seal
from ah.formalizer.state import Decision, Ground
from ah.formalizer.t3_sources import build_source_traces

from .templates import compatible_templates


def finish(state, release, selector):
    state.region_forest.attach_frames(state.frames)
    evidence = state.observation["frontier_evidence"]
    reports = set()
    for region in evidence.get("regions", ()):
        if region["kind"]=="attitude":
            parent=state.evidence[region["head"]].token_id
            for frame in state.frames:
                if frame.predicate_token_ref==parent:
                    frame.semantic["proposition_args"]["OBJECT"].update(attitude="EMBEDDED",holder_role="SUBJECT")
            continue
        if region["kind"] not in {"CONTENT", "QUOTE"}:
            continue
        marker = region["head"]
        _, start, end = evidence["tokens"][marker]
        from .grammar import governors
        lemma = evidence["forms"][region["evidence"][0]][0]
        if lemma not in governors(region["kind"]) and not any(
            probe["slot"] == "source" and tuple(probe["span"]) == (start, end) and probe["responses"][-1] == "1"
            for probe in evidence["probes"]
        ):
            raise ValueError("SCOPE_NOT_COVERED")
        parent = state.evidence[region["evidence"][0]].token_id
        for frame in state.frames:
            if frame.predicate_token_ref != parent:
                continue
            edge = frame.semantic.get("proposition_args", {}).get("OBJECT")
            if not edge or not edge.get("tree"):
                raise ValueError("SCOPE_NOT_COVERED")
            if region["kind"] == "QUOTE":
                reports.add(frame.frame_id)
                edge.update(attitude="QUOTED", holder_role="SUBJECT")
            elif edge.get("attitude") == "UNKNOWN":
                edge.update(attitude="EMBEDDED", holder_role="SUBJECT")
    prepare(state, declared_act=state.observation.get("request_kind"), reported_roots=reports)
    for tid, row in state.observation.get("incremental_references", {}).items():
        target = row["entity_ref"]
        decision = Decision("reference", tid, (target,))
        decision.selected = (target,)
        decision.outcome = "RESOLVED"
        decision.grounds.append(Ground("P", "active source supports", target))
        state.decisions[tid + "|reference"] = decision
        if row["reference_kind"] == "EVENT":
            state.observation.setdefault("event_bindings", {})[tid] = target
        else:
            state.observation.setdefault("group_reference_bindings", {})[tid] = row
    context = state.observation.get("context_snapshot", {})
    bindings = dict(state.observation.get("entity_bindings", {}))
    allowed = any(p.get("allow") for p in release.entries("OpenTemplatePolicy"))
    for frame in state.frames:
        data = frame.semantic
        roles = data["proposed_roles"]
        point = state.observation["frontier_evidence"].get("event_point")
        data["region"] = {"kind": "POINT", "point": point} if point is not None else data.get("explicit_region")
        for token in frame.argument_token_refs:
            form = data["morph_bindings"].get(token)
            if not form or form["pos"] != "NPRO" or form["person"] not in {"1st", "2nd"}:
                continue
            participant = data.get("speaker_context", context).get(
                "user_ref" if form["person"] == "1st" else "self_ref"
            )
            if data.get("quoted") and form["person"] == "1st" and form["number"] == "sing":
                speaker = data["discourse_scope"].get("speaker_mention")
                owner = next(
                    (f for f in state.frames if f.frame_id == data["discourse_scope"].get("owner_ref")), None
                )
                if speaker and owner and owner.semantic["morph_bindings"].get(speaker, {}).get("pos") == "NOUN":
                    unit = owner.semantic["lexical_units"][speaker]
                    mid = bindings.get(speaker)
                    if not mid:
                        mid = mention_entity_id(state, unit["mention_ref"])
                        state.observation.setdefault("local_reference_targets", {})[mid] = {
                            "mention_ref": unit["mention_ref"],
                            "label": unit["surface"],
                        }
                    bindings[token] = mid
                    continue
            if (
                not participant
                or form["number"] != "sing"
                or data.get("quoted")
                or bindings.get(token, participant) != participant
            ):
                data["structural_unresolved"] = True
                state.diag("DEICTIC_REFERENCE_UNKNOWN", token)
            else:
                bindings[token] = participant
        cid = "open:" + digest([state.source_uid, frame.frame_id])
        spec = {"candidate_id": cid, "sense_kind": "OPEN_LEXICAL", "roles": roles, "state_class": "UNKNOWN"}
        if data.get("structural_unresolved") or set(roles) != set(frame.argument_token_refs):
            spec = None
        else:
            compatible = list(compatible_templates(state, release, frame))
            if len(compatible) > 1 or (
                not compatible
                and state.observation["frontier_evidence"].get("senses", {}).get(frame.predicate_token_ref)
            ):
                spec = None
                data["structural_unresolved"] = True
            elif len(compatible) == 1:
                (spec,) = compatible
                cid = spec["candidate_id"]
        if spec and spec["sense_kind"] == "OPEN_LEXICAL" and not allowed:
            state.diag("OPEN_TEMPLATE_DISABLED", frame.frame_id)
            spec = None
        data["candidate_specs"] = {cid: spec} if spec else {}
        data["source_traces"] = build_source_traces(
            frame.frame_id,
            "predicate_value",
            rs_senses=[cid] if spec and spec["sense_kind"] == "KNOWN" else (),
            wc_applicable=False,
            open_candidate=cid if spec and spec["sense_kind"] == "OPEN_LEXICAL" else None,
            resource_versions=(release.sha256,),
        )
    state.observation["entity_bindings"] = bindings
    structural_seal(state)
    for frame in state.frames:
        ids = tuple(frame.semantic["candidate_specs"])
        d = Decision("predicate_value", frame.frame_id, ids)
        d.source_traces = frame.semantic["source_traces"]
        state.decisions[frame.frame_id + "|predicate_value"] = d
        d.lifecycle = "PROVISIONAL"
        if ids:
            d.selected = ids
            d.outcome = "RESOLVED"
            d.grounds.append(Ground("D", "validated frontier and argument roles", ids[0]))
        else:
            d.outcome = "UNRESOLVED"
    state.complete_t4()
    return state
