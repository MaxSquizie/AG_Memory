def build_input(memory, turn, text, steps, responses):
    payload = {
        "current_input": text,
        "recent_dialogue": [],
        "active_sources": [],
        "memory_results": [],
        "fragments": [],
    }
    if not memory:
        return payload
    log = memory.conversation
    ledger = memory.store.ledger
    live = ledger.paths()
    tags = {
        tuple(s["source_tag"])
        for k in live
        if (s := ledger.data["supports"][k]).get("source_tag")
        and s.get("discourse_scope", "default") == turn.scope
    }
    recent = []
    for source, row in reversed(log.entries.items()):
        actor = row["turn"]
        if source == turn.source or actor["scope"] != turn.scope:
            continue
        if {actor["speaker"], actor["addressee"]} != {turn.speaker, turn.addressee}:
            continue
        if any(
            tuple(f["source"]) in log.withdrawn
            or (f["tag"] and tuple(f["tag"]) not in tags)
            for f in row["fragments"]
        ):
            continue
        entry = {
            "speaker": "user" if actor["speaker"] == turn.speaker else "assistant",
            "text": row["text"][:800],
        }
        response = responses.get(source, {})
        if response.get("answer") and set(response["dependencies"]) <= tags:
            entry["reply"] = response["answer"][:800]
        recent.append(entry)
        if len(recent) >= 10:
            break
    payload["recent_dialogue"] = recent[::-1]
    for step in steps:
        if not step.boundary:
            continue
        address = step.decision.source
        result = memory.outcomes[address]
        report = result.report
        recorded = bool(
            report
            and report.applied
            and (report.observation_id, report.version) in tags
        )
        payload["fragments"].append(
            {
                "text": text[address[1] : address[2]],
                "recorded": recorded,
                "function": result.act["function"],
                "relation": (result.act.get("edge") or {}).get("relation"),
            }
        )
        for item in result.context:
            if item.get("discourse_only") or tuple(item["tag"]) not in tags:
                continue
            entry = {
                "speaker": "user" if item["speaker"] == "same" else "assistant",
                "text": item["text"],
            }
            if len(payload["active_sources"]) < 6 and entry not in payload["active_sources"]:
                payload["active_sources"].append(entry)
        for hit in result.matches:
            if hit.support in live and all(
                r["source"]["support"] in live for r in hit.relations
                if isinstance(r.get("source"),dict) and "support" in r["source"]
            ):
                payload["memory_results"].append(
                    {
                        "source": hit.evidence,
                        "answer": [v[1] for v in hit.answer] or True,
                    }
                )
        for edge in result.hypotheses:
            if all(edge[k]["support"] in live for k in ("source", "target")):
                payload.setdefault("hypotheses", []).append({
                    "relation": edge["kind"], "possible_cause": edge["source"]["text"],
                    "effect": edge["target"]["text"], "status": "HYPOTHESIS",
                })
        if result.proof and set(result.proof["supports"]) <= live:
            payload["memory_results"].append(
                {"deduction": True, "premises": result.proof["premises"]}
            )
    return payload
