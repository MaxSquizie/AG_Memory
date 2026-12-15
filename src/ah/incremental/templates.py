from collections import defaultdict

from ah.formalizer.canonical_ledger import digest
from .probes import ask


def snapshot(store, release, evidence):
    registered = defaultdict(list)
    for mapping in release.entries("TemplateMap"):
        registered[mapping["template_ref"]].append(mapping)
    result = {}
    for lemma, *_ in evidence["forms"]:
        if lemma in result:
            continue
        symbols = store.find_symbols_by_form(lemma)
        if len(symbols) != 1:
            continue
        result[lemma] = [m for t in store.find_templates_by_predicate(symbols[0].uid) for m in registered[t.uid]]
    return result


def candidates(release, mappings, lemma, pos, roles):
    senses = {s["sense_id"]: s for s in release.entries("R-S") if s["lemma"] == lemma and s["POS"] == pos}
    actual = set(roles)
    for mapping in mappings.get(lemma, ()):
        sid = mapping["sense_id"]
        if sid not in senses or sorted(mapping["roles"]) != sorted(roles):
            continue
        modes = set()
        for v in release.entries("R-V"):
            if v["sense_id"] != sid:
                continue
            available = {r["role_id"] for r in v["roles"]}
            required = {
                r["role_id"]
                for r in v["roles"]
                if not r.get("optionality") and r.get("cardinality", {}).get("min", 1)
            }
            if required <= actual <= available:
                modes.add(v.get("temporal_mode_hint") or v.get("state_class") or "UNKNOWN")
        if len(modes) == 1:
            yield mapping, modes.pop(), senses[sid].get("meaning_en")


def resolve_senses(step, text, store, release, selector):
    from .ir_compiler import FrontierGrammar, ROLES
    from .groups import unit_members

    d = step.decision
    reading = d.reading
    mappings = snapshot(store, release, FrontierGrammar(step).evidence())
    selected = []
    for root in reading.roots:
        if len(unit_members(reading, root)) > 1:
            continue
        form = reading.morphology[root]
        roles = [dict(d.roles).get(a.dependent, ROLES.get(a.label)) for a in reading.arcs if a.head == root]
        choices = list(candidates(release, mappings, form.lemma, form.pos, [r for r in roles if r]))
        if len(choices) < 2:
            continue
        options = tuple(f"{meaning} ({mode})" if meaning else mode for _, mode, meaning in choices)
        if not selector or len(set(options)) != len(options):
            raise ValueError("AMBIGUOUS")
        token = step.tokens[root]
        source, start, end = d.source
        probe, answer = ask(
            selector,
            source,
            (token.start, token.end),
            text[start:end],
            "Which registered meaning fits this predicate?",
            options,
            slot="sense",
            grounds=("memory_templates", release.sha256),
            offset=start,
        )
        if answer in (None, "0", "?"):
            raise ValueError({None: "PROBE_NO_ANSWER", "0": "NO_ALTERNATIVE", "?": "AMBIGUOUS"}[answer])
        selected.append(
            (f"tok:{token.start - start}:{token.end - start}", choices[int(answer) - 1][0]["sense_id"], probe)
        )
    return tuple(selected)


def compatible_templates(state, release, frame):
    roles = frame.semantic["proposed_roles"]
    form = frame.semantic["morph_bindings"][frame.predicate_token_ref]
    if len(frame.semantic["lexical_units"][frame.predicate_token_ref]["anchor_refs"]) > 1:
        return
    selected = state.observation["frontier_evidence"].get("senses", {}).get(frame.predicate_token_ref)
    for mapping, mode, _ in candidates(
        release, state.observation["memory_templates"], form["lemma"], form["pos"], list(roles.values())
    ):
        sid = mapping["sense_id"]
        if selected and sid != selected:
            continue
        yield {
            "candidate_id": sid + ":" + digest([roles, mapping])[:16],
            "sense_id": sid,
            "sense_kind": "KNOWN",
            "roles": roles,
            "state_class": mode,
        }
