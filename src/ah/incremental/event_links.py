from ah.formalizer.canonical_ledger import digest
from .semantic_choices import resolve


def links_for(step, text, tag, ledger):
    d = step.decision
    scope = d.scope
    if not tag or not scope or scope.binder is not None or not d.reading:
        return []
    if any(z.kind in {"conditional_mood", "attitude", "contrast"} for z in d.regions):
        return []
    reading = d.reading
    tokens = step.tokens
    offset = d.source[1]
    if scope.operator not in {"AND", "CAUSAL"} or len(reading.roots) < 2:
        return []
    endpoints = {}
    for sid in ledger.paths():
        support = ledger.data["supports"][sid]
        if tuple(support.get("source_tag") or ()) != tuple(tag):
            continue
        uid = support["conclusion_ref"]
        node = ledger.data["nodes"][uid]
        if (
            node.get("function_id")
            or not node.get("polarity", True)
            or node.get("proposition", {}).get("modality")
        ):
            continue
        endpoints[node.get("source_ref")] = (uid, sid)

    def endpoint(root):
        token = tokens[root]
        pair = endpoints.get(f"tok:{token.start - offset}:{token.end - offset}")
        if not pair:
            return
        ids = {root}
        while extra := {a.dependent for a in reading.arcs if a.head in ids} - ids:
            ids.update(extra)
        if max(ids) - min(ids) + 1 != len(ids):
            return
        a, b = tokens[min(ids)].start, tokens[max(ids)].end
        surface = text[a:b]
        first = reading.morphology[min(ids)]
        if (
            first.pos in {"VERB", "NPRO", "ADVB"}
            and not tokens[min(ids)].surface.isupper()
        ):
            surface = surface[:1].lower() + surface[1:]
        return dict(
            uid=pair[0], support=pair[1], span=[a, b], text=text[a:b], clause=surface
        )

    edges = []

    def add(kind, a, b, anchors):
        start, end = endpoint(a), endpoint(b)
        if not start or not end or start["uid"] == end["uid"]:
            return
        if kind == "COORDINATION" and not (start["span"][1] <= end["span"][0]):
            return
        edge = dict(
            kind=kind,
            source=start,
            target=end,
            tag=list(tag),
            scope=step.discourse_scope,
            anchors=list(anchors),
        )
        edges.append(dict(edge, id=digest(edge)))

    def visit(tree):
        if tree.operator not in {"AND", "CAUSAL"}:
            return
        if len(tree.children) == 2:
            left, right = tree.children
            if left.operator == right.operator == "ATOM":
                if tree.operator == "CAUSAL":
                    add("CAUSE", right.root, left.root, tree.anchors)
                else:
                    add("COORDINATION", left.root, right.root, tree.anchors)
        for child in tree.children:
            visit(child)

    if scope.tree:
        visit(scope.tree)
    elif scope.operator == "AND":
        for a, b in zip(reading.roots, reading.roots[1:]):
            add("COORDINATION", a, b, scope.markers)
    return edges


def evidence_for(log, tag, uid, live, scope):
    for edge in log.links.get(tuple(tag), ()):
        if edge["scope"] != scope or edge["target"]["uid"] != uid:
            continue
        if all(edge[k]["support"] in live for k in ("source", "target")):
            yield edge


def propose(outcome, selector, question):
    if outcome.matches or not selector:
        return
    for edge in outcome.candidates:
        a, b = edge["source"]["text"], edge["target"]["text"]
        text = a + "\n" + b
        try:
            result = resolve(
                "causal_hypothesis",
                selector,
                edge["tag"][0],
                (0, len(text)),
                text,
                (
                    ("possible", "Plausible cause"),
                    ("reject", "Unrelated or incompatible"),
                ),
                ("coordination", edge["id"], question.turn.source),
            )
            probe = result.probe
        except (ValueError, RuntimeError, OSError, LookupError, TypeError):
            continue
        outcome.probes.append(probe)
        if result.candidate == "possible":
            outcome.hypotheses.append(
                dict(
                    edge,
                    kind="CAUSE",
                    status=result.status,
                    basis=edge["id"],
                    probe=probe.effect,
                )
            )
