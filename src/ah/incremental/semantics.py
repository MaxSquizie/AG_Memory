from ah.formalizer.canonical_ledger import digest
from ah.formalizer.discourse_scopes import prepare
from ah.formalizer.seal import structural_seal
from ah.formalizer.state import Decision, Ground
from ah.formalizer.t3_sources import build_source_traces

from .templates import compatible_templates


def finish(state, release, selector):
    state.region_forest.attach_frames(state.frames)
    prepare(state, declared_act=state.observation.get("request_kind"))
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
            if len(compatible)>1 or (not compatible and frame.predicate_token_ref in state.observation["frontier_evidence"].get("senses",{})):
                spec=None
                data["structural_unresolved"]=True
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
