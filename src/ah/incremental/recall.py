from dataclasses import dataclass


@dataclass(frozen=True)
class Match:
    uid: str
    support: str
    tag: tuple
    scope: str
    answer: tuple
    evidence: str
    relations: tuple = ()


def anchored(binding, evidence):
    start = evidence["source"][1]
    tokens = evidence["tokens"]
    ref = binding["mention_ref"]
    span = evidence.get("mention_ranges", {}).get(ref)
    members = [
        i
        for i, (_, a, b) in enumerate(tokens)
        if (span and span[0] <= a - start and b - start <= span[1])
        or ref == f"tok:{a - start}:{b - start}"
    ]
    if not members:
        return
    heads = [
        i
        for i in members
        if not any(d == i and h in members for h, _, d, _ in evidence["arcs"])
    ]
    if len(heads) != 1:
        return
    head = heads[0]
    form = evidence["forms"][head]
    members.extend(
        d
        for h, label, d, _ in evidence["arcs"]
        if h == head and label == "case" and d not in members
    )
    return " ".join(tokens[i][0] for i in sorted(members)), form[0], set(form[2])


def response_form(role, mention):
    word, lemma, tags = mention
    if (
        role != "SUBJECT"
        or "ablt" not in tags
        or "NOUN" not in tags
        or not word.isalpha()
    ):
        return word
    from .morphology import analyzer

    options = {
        value.word
        for p in analyzer().parse(word)
        if p.normal_form == lemma
        and p.tag.case == "ablt"
        and (value := p.inflect({"nomn"}))
    }
    if len(options) != 1:
        return word
    surface = options.pop()
    return (
        surface.upper()
        if word.isupper()
        else surface.capitalize()
        if word.istitle()
        else surface
    )


def causal_answer(snapshot, node, live):
    evidence = snapshot["frontier_evidence"]
    scope = evidence.get("scope") or {}
    if scope.get("operator") != "CAUSAL":
        return
    effect, reason = scope["tree"]["children"]
    if effect["operator"] != "ATOM" or reason["operator"] != "ATOM":
        return
    tokens = evidence["tokens"]
    offset = evidence["source"][1]

    def ref(part):
        _, a, b = tokens[part["root"]]
        return f"tok:{a - offset}:{b - offset}"

    if node.get("source_ref") != ref(effect):
        return
    uid = live.get(ref(reason))
    if not uid:
        return
    indices = reason["anchors"]
    start = tokens[indices[0]][1] - offset
    end = tokens[indices[-1]][2] - offset
    return ("CAUSE", snapshot["text"][start:end], uid)


def lookup(session, question, active, tense=None, references=None):
    query = question.query
    ledger = session.store.ledger
    data = ledger.data
    causes = tuple(role.value for role in query.requested_roles) == ("CAUSE",)
    live = {}
    candidates = []
    for sid in ledger.paths():
        support = data["supports"][sid]
        uid = support["conclusion_ref"]
        if uid not in active or support.get("discourse_scope", "default") != question.turn.scope:
            continue
        candidates.append(sid)
        if causes:
            tag = tuple(support.get("source_tag") or ())
            live.setdefault(tag, {})[data["nodes"][uid].get("source_ref")] = uid
    found = []
    for sid in sorted(candidates):
        support = data["supports"][sid]
        uid = support["conclusion_ref"]
        node = data["nodes"][uid]
        if node.get("function_id") or not node.get("polarity", True):
            continue
        if node.get("proposition", {}).get("modality") or any(
            a["kind"] in {"attitude", "conditional_mood"}
            for a in node.get("proposition", {}).get("qualifications", ())
        ):
            continue
        tag = tuple(support.get("source_tag") or ())
        if len(tag) != 2:
            continue
        snapshot = session.binding.input_snapshot(*tag) or {}
        evidence = snapshot.get("frontier_evidence", {})
        if not evidence.get("forms"):
            continue
        predicate = anchored({"mention_ref": node.get("source_ref")}, evidence)
        if not predicate or predicate[1] != query.predicate.normalized_hint:
            continue
        if tense and tense not in predicate[2]:
            continue
        labels = {}
        for bid in support.get("binding_refs", ()):
            row = data["bindings"][bid]
            if row["status"] != "LIVE" or tuple(row["source_tag"]) != tag:
                continue
            mention = anchored(row, evidence)
            if mention:
                labels[row["target_ref"]] = mention
        args = node.get("actants", {})

        participant = args.get("SUBJECT")
        if participant and participant not in labels:
            if participant == question.turn.speaker:
                labels[participant] = ("Вы", "вы", set())
            elif participant == question.turn.addressee:
                labels[participant] = ("Я", "я", set())

        def matches(a, args=args, labels=labels):
            target = args.get(a.role.value)
            if not target:
                return False
            if references and a.role.value in references:
                return target == references[a.role.value]
            if a.normalized_hint in {"я", "ты"}:
                return target == (
                    question.turn.speaker
                    if a.normalized_hint == "я"
                    else question.turn.addressee
                )
            return target in labels and labels[target][1] == a.normalized_hint

        if not all(matches(a) for a in query.actants):
            continue
        if causes and "CAUSE" not in args:
            reason = causal_answer(snapshot, node, live[tag])
            if reason:
                found.append(Match(uid, sid, tag, question.turn.scope, (reason,), snapshot["text"],
                                   session.conversation.connections(tag, question.turn.scope, active)))
            continue
        if any(args.get(role.value) not in labels for role in query.requested_roles):
            continue
        answer = tuple(
            (
                role.value,
                response_form(role.value, labels[args[role.value]]),
                args[role.value],
            )
            for role in query.requested_roles
        )
        found.append(
            Match(
                uid,
                sid,
                tag,
                question.turn.scope,
                answer,
                snapshot.get("text", ""),
                session.conversation.connections(tag, question.turn.scope, active),
            )
        )
    return tuple(found)
