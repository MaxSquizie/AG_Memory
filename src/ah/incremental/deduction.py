from ah.integration.contracts import SeedReason


def recall_links(reader, request):
    store = reader.store._store
    active = {r.uid for r in reader.engine.workspace_refs()}
    visited = set()
    frontier = active
    for level in range(3):
        from .costs import charge
        charge("proof")
        targets = set()
        for uid in frontier:
            targets.update(
                g.uid
                for g in store.function_parents(uid)
                if g.function_id in {"IMPLIES", "FORALL"}
            )
            if level == 0:
                targets.update(
                    n.uid for n in store.hypernodes_for_actant(uid) if n.weight > 0
                )
                targets.update(
                    n.uid
                    for n in store.find_hypernodes_by_template(uid)
                    if n.weight > 0
                )
        targets -= visited
        if not targets:
            break
        for uid in sorted(targets | visited):
            reader.engine.seed(
                reader.store._core.ref(uid),
                request["query_seed"],
                reason=SeedReason.QUERY_RECALL,
            )
        reader._read_tick(request["decision_ref"], targets)
        frontier = targets.intersection(r.uid for r in reader.engine.workspace_refs())
        visited.update(targets)


def frame(forms, arcs, binder=None):
    subjects = [(h, d) for h, label, d, _ in arcs if label == "nsubj"]
    if len(subjects) != 1:
        return
    root, subject = subjects[0]
    if forms[root][1] != "VERB" or forms[subject][1] != "NOUN":
        return
    covered = {root, subject}
    if binder is not None:
        covered.add(binder)
    arguments = []
    for h, label, d, _ in arcs:
        if label == "nsubj" or label == "case":
            continue
        if h != root or label not in {"obj", "obl", "advmod"}:
            return
        prep = tuple(forms[j][0] for i, l, j, _ in arcs if i == d and l == "case")
        covered.add(d)
        covered.update(j for i, l, j, _ in arcs if i == d and l == "case")
        arguments.append((label, prep, forms[d][0], forms[d][1]))
    if len(covered) != len(forms):
        return
    return forms[subject][0], (
        forms[root][0],
        set(forms[root][2]) & {"past", "pres", "futr", "impr"},
        sorted(arguments),
    )


def derive(session, turn, step, outcome):
    reading = step.decision.reading
    if (
        not reading
        or len(reading.roots) != 1
        or step.decision.recovery
        or any(f.correction for f in reading.morphology)
    ):
        return
    query = frame(
        [(f.lemma, f.pos, f.grammemes) for f in reading.morphology],
        [(a.head, a.label, a.dependent, a.rule) for a in reading.arcs],
    )
    if not query or "impr" in query[1][1]:
        return
    subject, predicate = query
    ledger = session.store.ledger
    nodes = ledger.data["nodes"]
    active = set(outcome.active)
    facts, rules = {}, {}
    for sid in sorted(ledger.paths()):
        from .costs import charge
        charge("proof")
        support = ledger.data["supports"][sid]
        uid = support["conclusion_ref"]
        if uid not in active or support.get("discourse_scope", "default") != turn.scope:
            continue
        node = nodes[uid]
        tag = tuple(support.get("source_tag") or ())
        if len(tag) != 2 or not node.get("polarity", True):
            continue
        snapshot = session.binding.input_snapshot(*tag) or {}
        evidence = snapshot.get("frontier_evidence", {})
        forms = evidence.get("forms", ())
        arcs = evidence.get("arcs", ())
        quote = snapshot.get("text")
        if not forms or not arcs or not quote:
            continue
        if node.get("function_id") == "FORALL":
            operands = node["operands"]
            if len(operands) != 2 or not isinstance(operands[0], dict):
                continue
            implication = nodes[operands[1]]
            if (
                implication.get("function_id") != "IMPLIES"
                or len(implication["operands"]) != 2
            ):
                continue
            restrict, consequence = [nodes[x] for x in implication["operands"]]
            if any(
                n.get("actants", {}).get("SUBJECT") != operands[0]
                or not n.get("polarity", True)
                for n in (restrict, consequence)
            ):
                continue
            candidate = frame(forms, arcs, (evidence.get("scope") or {}).get("binder"))
            if (
                candidate
                and candidate[1] == predicate
                and candidate[0] == restrict.get("lexical_anchor")
                and consequence.get("lexical_anchor") == predicate[0]
            ):
                rules[candidate[0]] = sid, quote
        elif not node.get("function_id") and not node.get("proposition", {}).get(
            "modality"
        ):
            links = [
                (h, d)
                for h, l, d, r in arcs
                if l == "nsubj" and r == "nominal_predication"
            ]
            if len(links) != 1 or any(l not in {"nsubj", "cop"} for _, l, _, _ in arcs):
                continue
            root, member = links[0]
            if (
                forms[member][1] == "NOUN"
                and forms[member][0] == subject
                and forms[root][0] == node.get("lexical_anchor")
            ):
                facts[forms[root][0]] = sid, quote
    for key in sorted(facts.keys() & rules.keys()):
        premises = (rules[key], facts[key])
        return {
            "supports": [s for s, _ in premises],
            "premises": [q for _, q in premises],
        }
