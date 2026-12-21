from collections import defaultdict

from ah.formalizer.canonical_ledger import digest
from .probes import ask


def snapshot(store, release, evidence):
    registered = defaultdict(list)
    for mapping in release.entries("TemplateMap"):
        registered[mapping["template_ref"]].append(mapping)
    result = {}
    lemmas = [row[0] for row in evidence["forms"]]
    lemmas.extend(evidence.get("phrase_keys", {}).values())
    for lemma in lemmas:
        if lemma in result:
            continue
        symbols = store.find_symbols_by_form(lemma)
        result[lemma] = [m for symbol in sorted(symbols, key=lambda s: s.uid)
                         for t in store.find_templates_by_predicate(symbol.uid) for m in registered[t.uid]]
    return result


def candidates(release, mappings, lemma, pos, roles):
    from ah.formalizer.resources.bundle import lexical_entry
    entry = lexical_entry(release, lemma, lemma, pos)
    senses = {s["sense_id"]: s for s in release.entries("R-S") if s["sense_id"] in entry.senses}
    actual = set(roles)
    for mapping in mappings.get(lemma, ()):
        sid = mapping["sense_id"]
        if sid not in senses or sorted(mapping["roles"]) != sorted(roles):
            continue
        modes = set()
        for v in entry.frames:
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
        members = unit_members(reading, root)
        phrase = len(members) > 1
        form = reading.morphology[root]
        roles = [dict(d.roles).get(a.dependent, ROLES.get(a.label)) for a in reading.arcs if a.head == root]
        if any(z.kind in {"CONTENT", "QUOTE"} and z.evidence[0] == root for z in d.regions):
            roles.append("OBJECT")
        lemma = " ".join(reading.morphology[i].lemma for i in members)
        choices = list(candidates(release, mappings, lemma, form.pos, [r for r in roles if r]))
        if not choices or (len(choices) < 2 and not phrase):
            continue
        options = tuple(f"{meaning} ({mode})" if meaning else mode for _, mode, meaning in choices)
        if phrase:
            options += ("Literal composition without a registered phrase",)
        if not selector or len(set(options)) != len(options):
            raise ValueError("AMBIGUOUS")
        if not phrase and all(meaning for _, _, meaning in choices):
            options = tuple({"meaning": meaning, "mode": mode} for _, mode, meaning in choices)
        token = step.tokens[root]
        source, start, end = d.source
        probe, answer = ask(
            selector,
            source,
            (step.tokens[members[0]].start, step.tokens[members[-1]].end),
            text[start:end],
            "Which reading fits this whole phrase?" if phrase else "Which registered meaning fits this predicate?",
            options,
            slot="phrase" if phrase else "sense",
            grounds=("memory_templates", release.sha256),
            offset=start,
        )
        if answer in (None, "0", "?"):
            raise ValueError({None: "PROBE_NO_ANSWER", "0": "NO_ALTERNATIVE", "?": "AMBIGUOUS"}[answer])
        selected.append(
            (
                f"tok:{token.start - start}:{token.end - start}",
                choices[int(answer) - 1][0]["sense_id"] if int(answer) <= len(choices) else None,
                probe,
            )
        )
    return tuple(selected)


def compatible_templates(state, release, frame):
    roles = frame.semantic["proposed_roles"]
    form = frame.semantic["morph_bindings"][frame.predicate_token_ref]
    phrase = state.observation["frontier_evidence"].get("phrase_keys", {}).get(frame.predicate_token_ref)
    if len(frame.semantic["lexical_units"][frame.predicate_token_ref]["anchor_refs"]) > 1 and not phrase:
        return
    selected = state.observation["frontier_evidence"].get("senses", {}).get(frame.predicate_token_ref)
    if phrase and not selected:
        return
    for mapping, mode, _ in candidates(
        release,
        state.observation["memory_templates"],
        phrase or form["lemma"],
        form["pos"],
        [*roles.values(), *frame.semantic.get("proposition_args", {})],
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
