from ah.formalizer.canonical_ledger import digest


def snapshot(store, release, evidence):
    registered = {m["template_ref"]: m for m in release.entries("TemplateMap")}
    result = {}
    for lemma, *_ in evidence["forms"]:
        if lemma in result:
            continue
        symbols = store.find_symbols_by_form(lemma)
        if len(symbols) != 1:
            continue
        result[lemma] = [
            registered[t.uid] for t in store.find_templates_by_predicate(symbols[0].uid) if t.uid in registered
        ]
    return result


def compatible_templates(state, release, frame):
    roles = frame.semantic["proposed_roles"]
    form = frame.semantic["morph_bindings"][frame.predicate_token_ref]
    if len(frame.semantic["lexical_units"][frame.predicate_token_ref]["anchor_refs"]) > 1:
        return
    for mapping in state.observation["memory_templates"].get(form["lemma"], ()):
        if sorted(mapping["roles"]) != sorted(roles.values()):
            continue
        sid = mapping["sense_id"]
        modes = {
            v.get("temporal_mode_hint") or v.get("state_class") or "UNKNOWN"
            for v in release.entries("R-V")
            if v["sense_id"] == sid and sorted(r["role_id"] for r in v["roles"]) == sorted(mapping["roles"])
        }
        if len(modes) != 1:
            continue
        yield {
            "candidate_id": sid + ":" + digest([roles, mapping])[:16],
            "sense_id": sid,
            "sense_kind": "KNOWN",
            "roles": roles,
            "state_class": modes.pop(),
        }
