from ah.formalizer.ah_adapter import AHStoreAdapter
from ah.formalizer.canonical_ledger import CanonicalLedger, simultaneous


class AdmissionLedger(CanonicalLedger):
    def report_open(self, report):
        return CanonicalLedger(self.data).report_open(report)

    def exclusions(self):
        excluded = []
        for report in self.data["reports"].values():
            if not self.report_open(report):
                continue
            for ref in report["evidence_refs"]:
                rid = ref["record_id"]
                if ref.get("kind") == "CANDIDATE":
                    item = self.data["candidates"][rid]
                    excluded.append((item["content_key"], item.get("region"), item.get("discourse_scope", "default")))
                else:
                    assertion = self.data["assertions"].get(rid)
                    sid = assertion["support_record_id"] if assertion else rid
                    node = self.data["nodes"][self.data["supports"][sid]["conclusion_ref"]]
                    excluded.append((node["content_key"], assertion["region"] if assertion else None,
                                     self.data["supports"][sid].get("discourse_scope", "default")))
        return excluded

    def paths(self):
        excluded = self.exclusions()
        if not excluded:
            return super().paths()
        live = {}
        for sid, support in self.data["supports"].items():
            key = self.data["nodes"][support["conclusion_ref"]].get("content_key")
            regions = [a["region"] for a in self.data["assertions"].values()
                       if a["support_record_id"] == sid and a["status"] == "LIVE"]
            if not any(key == content and support.get("discourse_scope", "default") == scope and simultaneous(reg, area)
                       for content, area, scope in excluded for reg in regions or [None]):
                live[sid] = support
        return CanonicalLedger({**self.data, "supports": live}).paths()


class IncrementalStore(AHStoreAdapter):
    @property
    def ledger(self):
        return AdmissionLedger(self._store._state.formalizer_state, core=self._core)

    def inference_view(self, ledger):
        return AdmissionLedger(ledger.data, core=self._core)

    def active_bindings(self, active, ledger, paths):
        stamp = (id(ledger.data), ledger.data.get("wal_seq", 0))
        if getattr(self, "_binding_stamp", None) != stamp:
            from collections import defaultdict
            targets = defaultdict(set)
            premises = defaultdict(set)
            for bid, row in ledger.data["bindings"].items():
                targets[row["target_ref"]].add(bid)
            for sid, support in ledger.data["supports"].items():
                for bid in support.get("binding_refs", ()):
                    premises[bid].add(sid)
            self._targets, self._premises = targets, premises
            self._binding_stamp = stamp
        for bid in sorted({bid for uid in active for bid in self._targets.get(uid, ())}):
            row = ledger.data["bindings"][bid]
            live = [sid for sid in self._premises.get(bid, ()) if sid in paths
                    and ledger.data["supports"][sid].get("source_tag") == row.get("source_tag")]
            yield bid, row, sorted(live)

    def valid_replacement(self, payload):
        from ah.formalizer.run_binding import InterpretationRunBinding
        from ah.formalizer.canonical_ledger import digest
        binding=InterpretationRunBinding(self._journal)
        old,new=payload["source_tag"],payload["replacement_tag"]
        before,after=(binding.input_snapshot(*tag) or {} for tag in (old,new))
        author=before.get("context_snapshot",{}).get("user_ref")
        return (old[0]!=new[0] and author and author==after.get("context_snapshot",{}).get("user_ref")
            and before.get("discourse_scope")==after.get("discourse_scope")
            and after.get("replaces_observation")==old and payload["trigger_ref"]==digest([old,new])
            and before.get("structural_contract")==after.get("structural_contract")=="incremental")

    def resolve(self, report_id, *, trigger_ref):
        if not trigger_ref:
            raise ValueError("DECLARED_TRIGGER_REQUIRED")
        self.close_report(report_id, trigger_ref=trigger_ref)


def append_edge(store, binding, release, selector, *, src, rel, dst, provenance, scope, slot_id, grounds):
    from ah.formalizer.selection_protocol import load_decision_schema
    from ah.formalizer.v7_pipeline import interpret_full
    from .driver import Driver, Turn
    from .ir_compiler import FrontierGrammar, ROLES

    ledger = store.ledger
    if not grounds or not set(grounds) <= ledger.paths():
        raise ValueError("GROUNDS_REQUIRED")
    supports = [ledger.data["supports"][sid] for sid in grounds]
    if len(supports) != 1 or supports[0]["kind"] != "ROOT" or supports[0]["conclusion_ref"] != src:
        raise ValueError("SOURCE_GROUND_MISMATCH")
    tag = supports[0]["source_tag"]
    previous = binding.input_snapshot(*tag)
    original = previous["frontier_evidence"]
    node = ledger.data["nodes"][src]
    if not provenance.source or provenance.reply_to != previous["source_id"] or provenance.source == provenance.reply_to:
        raise ValueError("ADDRESSED_COMPLETION_REQUIRED")
    if (scope != previous.get("discourse_scope", "default") or scope != provenance.scope
            or original.get("scope") or node.get("function_id") or original.get("event_point") != provenance.event_point):
        raise ValueError("SCOPE_MISMATCH")
    if rel != slot_id or rel not in ROLES.values() or slot_id in node["actants"]:
        raise ValueError("SLOT_UNAVAILABLE")
    if not dst.strip() or dst != dst.strip():
        raise ValueError("EMPTY_COMPLETION")
    text = previous["text"] + " " + dst
    step = Driver().process(text, Turn(previous["source_id"], event_point=provenance.event_point))[-1]
    grammar = FrontierGrammar(step)
    next_data = grammar.evidence()
    size = len(original["tokens"])
    arcs = next_data["arcs"]
    if (len(next_data["tokens"]) != size + 1 or next_data["tokens"][-1][0] != dst
            or next_data["forms"][:size] != original["forms"] or arcs[:-1] != original["arcs"]
            or not arcs or arcs[-1][2] != size or ROLES.get(arcs[-1][1]) != rel
            or step.decision.reading.roots != (arcs[-1][0],)):
        raise ValueError("NOT_AN_EXTENSION")
    old_bindings = [ledger.data["bindings"][bid] for bid in supports[0]["binding_refs"]]
    version = tag[1]+1
    raw = {"source_id": previous["source_id"], "range": previous["range"],
           "source_revision": previous["source_revision"]+1, "supersedes_version": tag[1],
           "trigger_ref": provenance.source, "discourse_scope": scope,
           "entity_bindings": {b["mention_ref"]: b["target_ref"] for b in old_bindings},
           "entity_binding_grounds": {b["mention_ref"]: b.get("premise_support_refs", []) for b in old_bindings},
           "completion": {"source": [provenance.source, 0, len(dst)], "grounds": list(grounds),
                          "slot": slot_id, "prior": tag, "original": original["source"]}}
    return interpret_full(text, load_decision_schema(), selector, store, binding, release=release,
                          version=version, observation_id=tag[0], grammar=grammar, raw_input=raw)
