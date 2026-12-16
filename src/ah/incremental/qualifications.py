def attributes(evidence, token_ref):
    tokens = evidence["tokens"]
    offset = evidence["source"][1]
    result = []
    for region in evidence.get("regions", ()):
        if region["kind"] not in {
            "qualifier",
            "comparison",
            "quantity",
            "conditional_mood",
            "control",
            "contrast",
            "attitude",
            "implicit_subject",
        }:
            continue
        _, start, end = tokens[region["head"]]
        if token_ref != f"tok:{start - offset}:{end - offset}":
            continue
        result.append(
            dict(
                kind=region["kind"],
                values=list(region["evidence"]),
                words=[tokens[i] for i in region["members"]],
            )
        )
    return result


def wrap(emit, frag, tag, nid, attributes, offset, holder):
    from ah.formalizer.canonical_ledger import digest

    mark = next(a for a in attributes if a["kind"] == "conditional_mood")
    ((word, start, end),) = mark["words"]
    ref = f"tok:{start - offset}:{end - offset}"
    tid = "T:open:" + digest([tag, ref, "conditional_mood"])
    source = dict(source_ref=ref, source_tag=tag)
    emit(
        "ENSURE_TEMPLATE",
        dict(
            uid=tid,
            predicate_form=word,
            roles=["OBJECT"],
            semantic_status="UNLINKED",
            **source,
        ),
        frag,
    )
    actants = {"OBJECT": nid}
    content = dict(predicate=tid, actants=actants, modality="CONDITIONAL")
    ck = digest(content)
    identity = [ck, tag[0], ref]
    uid = "N:" + digest(identity)
    emit(
        "ENSURE_NODE",
        dict(
            uid=uid,
            template_ref=tid,
            actants=actants,
            semantic_status="UNLINKED",
            temporal_mode="UNKNOWN",
            identity_key=identity,
            content_key=ck,
            polarity=True,
            proposition=content,
            lexical_surface=word,
            lexical_anchor=word.casefold(),
            lexical_lemma=word.casefold(),
            lexical_source_refs=[ref],
            **source,
        ),
        frag,
    )
    emit(
        "MATERIALIZE_USAGE_LINK",
        dict(
            link_id="usage:" + digest([nid, uid, "OBJECT", "ATTITUDE", tag]),
            node_ref=nid,
            parent_ref=uid,
            position="OBJECT",
            kind="ATTITUDE",
            attitude="HYPOTHETICAL",
            holder_ref=holder,
            source_tag=tag,
        ),
        frag,
    )
    return uid, ck
