from dataclasses import asdict, dataclass, replace

from ah.formalizer.addressing import resolve_observation
from ah.formalizer.canonical_ledger import digest
from ah.formalizer.pipeline import MorphProvider
from ah.formalizer.selection_protocol import ProtocolError, load_decision_schema
from ah.formalizer.state import ResourceProvenance
from ah.formalizer.tp_proposer import (
    Hypothesis,
    StructureProposalReply,
    TEdge,
    TNode,
    validate_structure_reply,
)
from ah.formalizer.v7_pipeline import interpret_full
from ah.russian_grammar.prepositions import TOKEN

from .driver import Step
from .execution import active_run
from .grammar import QUESTIONS, ROLES, supports_dependency
from .groups import unit_members


def mention_ranges(step):
    reading = step.decision.reading
    offset = step.decision.source[1]
    result = {}
    for arc in reading.arcs:
        if arc.head not in reading.roots or arc.label not in {*ROLES, "obl", "advmod"}:
            continue
        indices = unit_members(reading, arc.dependent)
        if len(indices) < 2:
            continue
        tokens = [step.tokens[i] for i in indices]
        refs = [f"tok:{t.start - offset}:{t.end - offset}" for t in tokens]
        result["mention:" + digest(refs)] = [
            tokens[0].start - offset,
            tokens[-1].end - offset,
        ]
    return result


@dataclass(frozen=True, slots=True)
class FrontierGrammar:
    token_pattern = TOKEN

    step: Step
    relative_host: int | None = None
    senses: tuple = ()

    def spellings(self):
        return {i: f.correction for i, f in enumerate(self.step.decision.reading.morphology) if f.correction}

    def memory_templates(self, store, release):
        from .templates import snapshot

        return snapshot(store, release, self.evidence())

    def evidence(self):
        decision = self.step.decision
        reading = decision.reading
        if not decision.admissible or reading is None or reading.pending or not reading.roots:
            raise ValueError("FRONTIER_NOT_ADMITTED")

        if not all(supports_dependency(decision, a) for a in reading.arcs):
            raise ValueError("SCOPE_NOT_COVERED")
        phrases = {}
        offset = decision.source[1]
        for root in reading.roots:
            members = unit_members(reading, root)
            if len(members) > 1:
                t = self.step.tokens[root]
                phrases[f"tok:{t.start - offset}:{t.end - offset}"] = " ".join(
                    reading.morphology[i].lemma for i in members
                )
        return {
            **({"phrase_keys": phrases} if phrases else {}),
            "source": list(decision.source),
            "event_point": self.step.event_point,
            "scope": asdict(decision.scope) if decision.scope else None,
            **({"regions": [asdict(z) for z in decision.regions]} if decision.regions else {}),
            "tokens": [[t.surface, t.start, t.end] for t in self.step.tokens],
            "roles": list(decision.roles),
            **({"mention_ranges": ranges} if (ranges := mention_ranges(self.step)) else {}),
            "forms": [
                [f.lemma, f.pos, sorted(f.grammemes), f.source, f.correction] for f in reading.morphology
            ],
            "arcs": [[a.head, a.label, a.dependent, a.rule] for a in reading.arcs],
            "probes": [asdict(p) for p in decision.probes] + [asdict(p) for _, _, p in self.senses],
            **(
                {
                    "senses": {k: sid for k, sid, _ in self.senses},
                    "sense_order": [k for k, _, _ in self.senses],
                }
                if self.senses
                else {}
            ),
        }

    def bind_mentions(self, state, release):
        for z in self.step.decision.regions:
            if z.kind != "nominal_clause":
                continue
            from ah.formalizer.composition_tree import internalize

            frames = {f.predicate_token_ref: f for f in state.frames}
            parent = frames[state.evidence[z.parent].token_id]
            child = frames[state.evidence[z.head].token_id]
            index, role = z.evidence
            host = state.evidence[index].token_id
            parent.semantic.setdefault("nominal_args", []).append(
                {
                    "frame_ref": child.frame_id,
                    "host_token_ref": host,
                    "host_role": role,
                }
            )
            internalize([child], child=child, parent=parent)
            child.semantic["owned_token_refs"] = [
                state.evidence[i].token_id for i in z.members
            ]
        if self.relative_host is not None and state.frames:
            from ah.formalizer.composition_tree import internalize

            parent, child = state.frames
            host = state.evidence[self.relative_host].token_id
            parent.semantic["nominal_args"] = [
                {
                    "frame_ref": child.frame_id,
                    "host_token_ref": host,
                    "host_role": "OBJECT",
                }
            ]
            internalize([child], child=child, parent=parent)
            parent.semantic["owned_token_refs"] = [
                t.token_id for t in state.evidence[: self.relative_host + 1]
            ]
            ground = state.observation["dialogue_ground"]
            child.semantic["speaker_context"] = {
                "user_ref": ground["speaker"],
                "self_ref": ground["addressee"],
            }
            child.semantic["owned_token_refs"] = [t.token_id for t in state.evidence[self.relative_host :]]

        for token, form in zip(state.evidence, self.step.decision.reading.morphology):
            if form.pos != "NPRO" or "3per" not in form.grammemes:
                continue
            if token.token_id in state.observation.get(
                "entity_bindings", {}
            ) or token.token_id in state.observation.get("incremental_references", {}):
                continue
            for frame in state.frames:
                if token.token_id not in frame.argument_token_refs:
                    continue
                unit = frame.semantic["lexical_units"][token.token_id]
                unit["reference_constraint"] = {
                    "raw": token.span,
                    "source_range": [token.start, token.end],
                    "head_ref": token.token_id,
                    "anchor_refs": [token.token_id],
                    "identity_constraint": "CONTEXTUAL",
                    "decision_ref": token.token_id + "|reference",
                    "rule_ids": ["ADR1_UNRESOLVED_PRONOUN"],
                    "resource_sha256": release.sha256,
                }
                state.diag("NO_ANTECEDENT", token.token_id)

    def finish(self, state, release, selector):
        from .semantics import finish

        return finish(state, release, selector)

    def __call__(self, state, release, request):
        evidence = self.evidence()
        if digest(evidence) != digest(state.observation["frontier_evidence"]):
            raise ProtocolError("FRONTIER_STALE")
        reading = self.step.decision.reading
        scope = self.step.decision.scope
        if len(state.evidence) != len(self.step.tokens):
            raise ProtocolError("TOKEN_ALIGNMENT")
        ids = []
        bindings = {}
        for ev, token, form in zip(state.evidence, self.step.tokens, reading.morphology, strict=True):
            offset = self.step.decision.source[1]
            if (ev.span, ev.start + offset, ev.end + offset) != (
                token.surface,
                token.start,
                token.end,
            ):
                raise ProtocolError("TOKEN_ALIGNMENT")
            variants = ev.variants
            aux = next((a for a in reading.arcs if a.head == len(ids) and a.label == "aux"), None)
            if aux:
                from .analytic import Future, auxiliary, future_form
                if not auxiliary(aux.dependent_reading):
                    raise ProtocolError("INVALID_AUXILIARY")
                if (not isinstance(form, Future) or form.infinitive not in self.step.domains[len(ids)]
                    or form.infinitive.pos != "INFN" or form.infinitive.aspect != "impf"
                    or reading.morphology[aux.dependent] != aux.dependent_reading
                    or future_form(form.infinitive, aux.dependent_reading, aux.dependent) != form):
                    raise ProtocolError("UNVERIFIED_MORPHOLOGY")
                form = form.infinitive
            if form.source == "notation" and any(
                z.kind == "abbreviation" and z.members[-1] == len(ids) and z.evidence == (token.surface,)
                for z in self.step.decision.regions
            ):
                ids.append(ev.token_id)
                continue
            if form.source == "predicted" and ev.is_oov() and not form.correction:
                if form.pos not in {"NOUN", None} or len(ids) in reading.roots:
                    raise ProtocolError("UNVERIFIED_MORPHOLOGY")
                ids.append(ev.token_id)
                continue
            matches = [
                v
                for v in variants
                if v.lemma == form.lemma
                and v.pos == form.pos
                and (not form.case or MorphProvider._CASE_MAP.get(form.case) in v.cases
                     or (form.case not in MorphProvider._CASE_MAP and form.case in v.features))
                and (not form.number or v.number == form.number)
                and (not form.gender or v.gender == form.gender)
                and v.features.issubset(form.grammemes)
                and (not form.transitivity or form.transitivity in v.features)
                and (not form.tense or MorphProvider._TENSE.get(form.tense) == v.tense)
                and (not form.mood or MorphProvider._MOOD.get(form.mood) == v.mood)
            ]
            if len(matches) != 1:
                raise ProtocolError("MORPHOLOGY_UNRESOLVED")
            ids.append(ev.token_id)
            value = asdict(matches[0])
            bindings[ev.token_id] = {
                **value,
                "cases": sorted(value["cases"]),
                "features": sorted(value["features"]),
            }
        nodes = []
        edges = []
        entities = {}

        def node(kind, *indices):
            nodes.append(TNode(kind, tuple(ids[i] for i in indices)))
            return len(nodes) - 1

        def operator(kind, anchors, children):
            parent = node(kind, *anchors)
            edges.extend(TEdge("OPERAND", parent, child, scope=True) for child in children)
            return parent

        def unit(kind, index):
            members = unit_members(reading, index)
            if len(members) == 1:
                return node(kind, index)
            if max(members) - min(members) + 1 != len(members):
                raise ProtocolError("DISCONTINUOUS_GROUP")
            nodes.append(TNode(kind, tuple(ids[i] for i in sorted(members)), head_anchor=ids[index]))
            return len(nodes) - 1

        relative_hosts = {
            z.evidence[1]: z.evidence[0]
            for z in self.step.decision.regions
            if z.kind == "relative_binding"
        }

        def entity(index):
            index = relative_hosts.get(index, index)
            if index not in entities:
                entities[index] = unit("ENTITY", index)
            return entities[index]

        parts = []
        for root in reading.roots:
            predicate = unit("PREDICATE", root)
            predicate_members = set(unit_members(reading, root))
            body = predicate
            for region in self.step.decision.regions:
                if region.kind=="control" and region.head==root and region.evidence[0] is not None and not any(a.head==root and a.label=="nsubj" for a in reading.arcs):
                    edges.append(TEdge("ARGUMENT",predicate,entity(region.evidence[0]),"SUBJECT"))
            qualifiers = {r.evidence[0] for r in self.step.decision.regions if r.kind=="qualifier" and r.head==root}
            for arc in reading.arcs:
                if arc.dependent in qualifiers or arc.dependent in predicate_members:
                    continue
                if arc.head != root or arc.label in {
                    "amod",
                    "cop",
                    "aux:pass",
                    "aux",
                    "discourse",
                    "vocative",
                    "punct",
                    "parataxis",
                }:
                    continue
                if arc.label == "advmod" and dict(self.step.decision.roles).get(arc.dependent) == "TIME":
                    time = node("TIME", *unit_members(reading, arc.dependent))
                    edges.append(TEdge("TIME_SCOPE", predicate, time))
                elif arc.dependent in dict(self.step.decision.roles):
                    edges.append(
                        TEdge(
                            "ARGUMENT",
                            predicate,
                            entity(arc.dependent),
                            dict(self.step.decision.roles)[arc.dependent],
                        )
                    )
                elif arc.label == "neg":
                    body = operator("NOT", (arc.dependent,), (body,))
                else:
                    edges.append(
                        TEdge(
                            "ARGUMENT",
                            predicate,
                            entity(arc.dependent),
                            ROLES[arc.label],
                        )
                    )
            parts.append(body)
        if any(
            a.head not in reading.roots
            and a.rule not in {"attribute_degree", "infinitive_object"}
            and not (a.label == "punct" and a.rule in {"series", "detached_member"})
            and a.label
            not in {
                "case",
                "amod",
                "nmod",
                "appos",
                "clarification",
                "nummod",
                "compound",
                "flat",
                "conj",
                "cc",
            }
            for a in reading.arcs
        ):
            raise ProtocolError("UNSUPPORTED_NESTING")

        def universal(binder, subject, body):
            variable = node("BOUND_VAR", binder)
            edges.append(TEdge("BIND", variable, entity(subject)))
            restriction = node("PREDICATE", subject)
            edges.append(TEdge("ARGUMENT", restriction, entity(subject), "SUBJECT"))
            implication = operator("IMPLIES", (binder,), (restriction, body))
            return operator("FORALL", (binder,), (variable, implication))

        if scope and scope.tree:
            by_root = dict(zip(reading.roots, parts, strict=True))

            def emit(tree):
                if tree.operator == "ATOM":
                    return by_root[tree.root]
                # AND elimination exposes immediate operands. Preserve all
                # conjuncts without crossing attribution or other operators.
                if tree.operator == "AND" and any(
                    c.operator == "AND" for c in tree.children
                ):
                    anchors = []

                    def conjuncts(branch):
                        if branch.operator != "AND":
                            yield emit(branch)
                            return
                        anchors.extend(branch.anchors)
                        for child in branch.children:
                            yield from conjuncts(child)

                    operands = tuple(conjuncts(tree))
                    return operator("AND", tuple(sorted(anchors)), operands)
                children = tuple(emit(child) for child in tree.children)
                if tree.operator == "FORALL":
                    (binder,) = tree.anchors
                    return universal(binder, binder + 1, children[0])
                if tree.operator in {"CONTENT", "QUOTE","EMBED"}:
                    parent, child = children
                    if nodes[parent].kind != "PREDICATE":
                        raise ProtocolError("SCOPE_NOT_COVERED")
                    edges.append(TEdge("ATTITUDE", parent, child, "OBJECT"))
                    return parent
                if tree.operator == "CAUSAL":
                    return operator("AND", tree.anchors, children)
                return operator(tree.operator, tree.anchors, children)

            body = emit(scope.tree)
        else:
            body = (
                parts[0]
                if len(parts) == 1 or self.relative_host is not None or relative_hosts
                else operator(scope.operator, scope.markers, parts)
            )
        if scope and not scope.tree and scope.operator in {"POSSIBLE", "NECESSARY"}:
            body = operator(scope.operator, scope.markers, (body,))
        if scope and scope.binder is None and scope.negation is not None:
            body = operator("NOT", (scope.negation,), (body,))
        if scope and scope.binder is not None:
            quantified = universal(scope.binder, scope.subject, body)
            if scope.negation is not None:
                operator("NOT", (scope.negation,), (quantified,))
        hid = "incremental:" + digest(evidence)
        hyp = Hypothesis(hid, tuple(nodes), tuple(edges), alignment=tuple(ids))
        valid = validate_structure_reply(request, StructureProposalReply((hyp,)))
        provenance = ResourceProvenance(
            ("ADR1_PREFIX",), {"release": release.sha256, "evidence": digest(evidence)}
        )
        return valid, {hid: provenance}, {hid: bindings}


def commit_frontier(
    step,
    text,
    store,
    binding,
    release,
    selector,
    *,
    version=1,
    source_revision=1,
    morph=None,
    references=(),
    trigger=None,
    reads=(),
    reference_probes=(),
    replacement=None,
    dependencies=(),
):
    source, start, end = step.decision.source
    recovery = step.decision.recovery
    grounded = {}
    fragment = text[start:end]
    if recovery and recovery.scope:
        if not step.decision.admissible or any(
            text[t.start : t.end] != t.surface for t in step.tokens
        ):
            raise ValueError("SOURCE_CHANGED")
        from .parallel import verify_sources

        verify_sources(recovery, {source: (None, text)})
        if references:
            raise ValueError("ELLIPSIS_UNGROUNDED")
        grounded["ellipsis_ground"] = {
            "antecedent": list(recovery.antecedent),
            "fragments": [list(f) for f in recovery.fragments],
            "inherited": list(recovery.inherited),
            "original": fragment,
        }
        fragment = " ".join(t.surface for t in recovery.tokens)
        step = replace(
            step,
            tokens=recovery.tokens,
            domains=tuple((getattr(f,"infinitive",f),) for f in recovery.reading.morphology),
            decision=replace(
                step.decision,
                source=(source, 0, len(fragment)),
                recovery=None,
                reading=recovery.reading,
                scope=recovery.scope,
            ),
        )
        text = fragment
    grammar = FrontierGrammar(step)
    grammar.evidence()
    if any(text[t.start : t.end] != t.surface for t in step.tokens):
        raise ValueError("SOURCE_CHANGED")
    if release is None:
        raise ValueError("RESOURCE_MISSING")
    release.validate_store(store._store)
    from .templates import resolve_senses

    oid = resolve_observation(source, start, end, binding=binding)
    edit = {}
    if source_revision > 1:
        versions = binding.versions(oid)
        for previous_version in reversed(versions):
            old = binding.input_snapshot(oid, previous_version)
            if not old:
                continue
            if old.get("source_revision", 1) == source_revision:
                version = previous_version
                edit = {k: old[k] for k in ("supersedes_version", "trigger_ref") if k in old}
            else:
                version = previous_version + 1
                edit = {"supersedes_version": previous_version, "trigger_ref": f"source_revision:{source_revision}"}
            break
    frozen = binding.input_snapshot(oid, version)
    if not frozen and version > 1 and not edit:
        frozen = binding.input_snapshot(oid, version - 1)
    if frozen:
        from .probes import Probe

        evidence = frozen.get("frontier_evidence", {})
        saved = evidence.get("senses", {})
        probes = [Probe(**data) for data in evidence.get("probes", ()) if data["slot"] in {"sense", "phrase"}]
        readings = []
        for key, probe in zip(evidence.get("sense_order", ()), probes, strict=True):
            readings.append((key, saved[key], probe))
        grammar = FrontierGrammar(step, senses=tuple(readings))
    else:
        grammar = FrontierGrammar(step, senses=resolve_senses(step, text, store._store, release, selector))
    revision = {}
    if version != 1 and not edit:
        if not trigger or not references or version < 2:
            raise ValueError("DECLARED_TRIGGER_REQUIRED")
        oid = resolve_observation(source, start, end, binding=binding)
        previous = binding.input_snapshot(oid, version - 1)
        if not previous or digest(previous["frontier_evidence"]) != digest(grammar.evidence()):
            raise ValueError("SOURCE_CHANGED")
        revision = {"supersedes_version": version - 1, "trigger_ref": trigger}
    bindings = dict(previous.get("entity_bindings", {})) if revision else {}
    grounds = dict(previous.get("entity_binding_grounds", {})) if revision else {}
    typed = {}
    assigned = set()
    for index, entity, supports in references:
        if (
            index < 0
            or index >= len(step.tokens)
            or not supports
            or not set(supports) <= store.ledger.paths()
        ):
            raise ValueError("REFERENCE_UNKNOWN")
        token = step.tokens[index]
        ref = f"tok:{token.start - start}:{token.end - start}"
        if ref in assigned or not any(
            a.dependent == index and a.label in ROLES for a in step.decision.reading.arcs
        ):
            raise ValueError("INVALID_MENTION")
        if not store.has_uid(entity) or store._store.kind_of(entity).value not in {
            "M",
            "K",
            "N",
            "G",
        }:
            raise ValueError("INVALID_ENTITY")
        kind = store._store.kind_of(entity).value
        if kind != "M" or reads or reference_probes:
            from types import SimpleNamespace

            from ah.formalizer.context_receipts import validate

            relevant = [
                r
                for r in reads
                if ref in r["request"]["cue_token_refs"]
                and any(
                    row["entity_ref"] == entity and set(row["premise_support_refs"]) == set(supports)
                    for row in r["rows"]
                )
            ]
            if len(relevant) != 1 or not any(
                p["slot"] == "reference"
                and tuple(p["span"]) == (token.start, token.end)
                and p["responses"][-1].isdigit()
                and 0 < int(p["responses"][-1]) <= len(p["options"])
                and len(p["grounds"]) == 3 + len(p["options"])
                and p["grounds"][2 + int(p["responses"][-1])] == digest([entity, supports])
                for p in reference_probes
            ):
                raise ValueError("REFERENCE_UNKNOWN")
            request = relevant[0]["request"]
            reader = SimpleNamespace(
                store=store,
                release=release,
                run_id=request["run_id"],
                base={"memory_hash": request["memory_hash"]},
            )
            if validate(reader, relevant)["status"] != "CURRENT":
                raise ValueError("STALE_CONTEXT")
        for sid in supports:
            support = store.ledger.data["supports"][sid]
            if support.get("discourse_scope", "default") != step.discourse_scope:
                raise ValueError("SCOPE_MISMATCH")
            if kind in {"N", "G"}:
                if support["conclusion_ref"] != entity:
                    raise ValueError("UNRELATED_GROUND")
                continue
            if not any(
                store.ledger.data["bindings"][bid]["target_ref"] == entity
                for bid in support.get("binding_refs", ())
            ):
                raise ValueError("UNRELATED_GROUND")
        assigned.add(ref)
        if kind == "M":
            bindings[ref] = entity
        else:
            typed[ref] = {
                "entity_ref": entity,
                "reference_kind": "GROUP" if kind == "K" else "EVENT",
                "premise_support_refs": list(supports),
            }
            if kind == "K":
                typed[ref]["member_refs"] = sorted(
                    m.uid for m in store._store.get_element_any_domain(entity).members
                )
        grounds[ref] = list(supports)
    return interpret_full(
        fragment,
        load_decision_schema(),
        selector,
        store,
        binding,
        release=release,
        morph=morph,
        version=version,
        grammar=grammar,
        run_id=active_run.get().run_id if active_run.get() else None,
        raw_input={
            "source_id": source,
            "range": [start, end],
            "source_revision": source_revision,
            **grounded,
            **edit,
            **revision,
            **({"reading_support_refs":list(dependencies)} if dependencies else {}),
            **({"replaces_observation":list(replacement)} if replacement else {}),
            **({"incremental_references": typed} if typed else {}),
            "context_receipts": list(reads),
            "reference_probes": list(reference_probes),
            "time_anchor": step.time_anchor,
            "context_snapshot": {"user_ref": step.speaker, "self_ref": step.addressee},
            "discourse_scope": step.discourse_scope,
            "entity_bindings": bindings,
            "entity_binding_grounds": grounds,
        },
    )


def commit_answer(driver, step, store, binding, release, selector):
    from dataclasses import replace

    from ah.russian_grammar.parser import Occurrence

    from .compiler import Reading

    answer = step.decision
    if not answer.admissible or not answer.answer:
        raise ValueError("ANSWER_NOT_ADMITTED")
    expectation, form = answer.answer
    question_source = expectation.turn.source
    _, question_text, prior = driver.history[question_source]
    turn, answer_text, current = driver.history[answer.source[0]]
    addressed = turn.reply_to == question_source and turn.reply_span in (
        None,
        expectation.span,
    )
    if step not in current or not (any(p.slot == "dialogue" for p in answer.probes) or addressed):
        raise ValueError("ANSWER_UNGROUNDED")
    (original,) = (
        s
        for s in prior
        if s.decision.query == expectation
        or (
            s.decision.query
            and s.decision.query.span == expectation.span
            and s.decision.query.query == expectation.query
        )
    )
    reading = original.decision.reading
    (role,) = expectation.query.requested_roles
    (gap,) = (
        a
        for a in reading.arcs
        if (ROLES.get(a.label) == role.value and a.dependent_reading.lemma in {"что", "кто"})
        or (a.label == "advmod" and QUESTIONS.get(a.dependent_reading.lemma) == role)
    )
    q0, q1 = expectation.span
    _, a0, a1 = answer.source
    source = question_text[q0:q1] + "\n" + answer_text[a0:a1]
    tokens = tuple(Occurrence(t.surface, t.start - q0, t.end - q0) for t in original.tokens)
    offset = q1 - q0 + 1 - a0
    tokens += tuple(Occurrence(t.surface, t.start + offset, t.end + offset) for t in step.tokens)
    arcs = tuple(
        replace(
            a,
            dependent=len(original.tokens),
            dependent_reading=form,
            rule="addressed_reply",
        )
        if a == gap
        else a
        for a in reading.arcs
    )
    relative_host = None
    if len(step.tokens) > 1:
        from .dialogue import relative_answer
        from .prefix_pairs import PrefixPairs

        prefix = PrefixPairs()
        for token in step.tokens:
            prefix.append(token)
        forms, children, root = relative_answer(prefix)
        relative_host = len(original.tokens)
        arcs += tuple(
            replace(a, head=a.head + relative_host, dependent=a.dependent + relative_host) for a in children
        )
        resolved = Reading(
            (*reading.morphology, *forms),
            arcs,
            (*reading.roots, root + relative_host),
            (),
        )
    else:
        resolved = Reading((*reading.morphology, form), arcs, reading.roots, ())
    if gap.label == "advmod":
        answer = replace(answer, roles=((len(original.tokens), role.value),))
    composite = replace(
        step,
        tokens=tokens,
        decision=replace(answer, reading=resolved, source=(turn.source, 0, len(source))),
    )
    if relative_host is not None:
        roles = tuple((idx + relative_host, role) for idx, role in answer.roles)
        composite = replace(composite, decision=replace(composite.decision, roles=roles))
    grammar = FrontierGrammar(composite, relative_host)
    release.validate_store(store._store)
    state, report = interpret_full(
        source,
        load_decision_schema(),
        selector,
        store,
        binding,
        release=release,
        grammar=grammar,
        run_id=active_run.get().run_id if active_run.get() else None,
        raw_input={
            "source_id": turn.source,
            "source_revision": turn.source_revision,
            "range": [a0, a1],
            "time_anchor": turn.time_anchor,
            "discourse_scope": turn.scope,
            "context_snapshot": {"user_ref": turn.addressee, "self_ref": turn.speaker},
            "dialogue_ground": {
                "question": list(original.decision.source),
                "answer": list(answer.source),
                "speaker": turn.speaker,
                "addressee": turn.addressee,
                "scope": turn.scope,
                "role": role.value,
                "reply_to": turn.reply_to,
            },
        },
    )
    driver.settle_answer(answer, report.applied)
    return state, report


def commit_ellipsis(driver, step, store, binding, release, selector):
    from dataclasses import replace

    d = step.decision
    source, start, end = d.source
    recovery = d.recovery
    if not recovery or not d.admissible or step not in driver.history[source][2]:
        raise ValueError("ELLIPSIS_UNGROUNDED")
    if recovery.scope and not recovery.previous_clause:
        return commit_frontier(step,driver.history[source][1],store,binding,release,selector,
                               source_revision=driver.history[source][0].source_revision)
    parent, left, right = recovery.antecedent
    oid = resolve_observation(parent, left, right, binding=binding)
    ledger = store.ledger
    live = ledger.paths()
    grounds = [
        sid
        for sid, support in ledger.data["supports"].items()
        if sid in live and support["kind"] == "ROOT"
        and support["source_tag"][0] == oid
        and support.get("discourse_scope", "default") == step.discourse_scope
    ]
    if len(grounds) != 1:
        raise ValueError("ELLIPSIS_UNGROUNDED")
    original = binding.input_snapshot(*ledger.data["supports"][grounds[0]]["source_tag"])
    if not original or original["text"] != driver.history[parent][1][left:right]:
        raise ValueError("SOURCE_CHANGED")
    pieces = [driver.history[s][1][i:j] for s, i, j in recovery.fragments]
    if recovery.inherited:
        from .parallel import verify_sources
        verify_sources(recovery,driver.history)
        pieces=[t.surface for t in recovery.tokens]
    if pieces != [t.surface for t in recovery.tokens]:
        raise ValueError("SOURCE_CHANGED")
    text = " ".join(pieces)
    composite = replace(
        step,
        tokens=recovery.tokens,
        domains=tuple((getattr(f,"infinitive",f),) for f in recovery.reading.morphology),
        decision=replace(d, source=(source, 0, len(text)), reading=recovery.reading, scope=recovery.scope),
    )
    release.validate_store(store._store)
    return interpret_full(
        text,
        load_decision_schema(),
        selector,
        store,
        binding,
        release=release,
        grammar=FrontierGrammar(composite),
        run_id=active_run.get().run_id if active_run.get() else None,
        raw_input={
            "source_id": source,
            "range": [start, end],
            "source_revision": driver.history[source][0].source_revision,
            "discourse_scope": step.discourse_scope,
            "context_snapshot": {"user_ref": step.speaker, "self_ref": step.addressee},
            "time_anchor": step.time_anchor,
            "entity_binding_grounds": {
                f"tok:{t.start}:{t.end}": grounds
                for t in recovery.tokens
                if t != recovery.tokens[recovery.reading.roots[0]]
            },
            "ellipsis_ground": {
                "antecedent": list(recovery.antecedent),
                "inherited": list(recovery.inherited),
                "fragments": [list(p) for p in recovery.fragments],
            },
        },
    )
