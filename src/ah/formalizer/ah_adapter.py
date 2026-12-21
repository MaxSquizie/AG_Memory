"""Durable canonical AH writer. WAL is the commit boundary, not a post-write log.

Prepare on a COW core, validate every operation, append one checksummed fsync unit,
then publish. Recovery restores that exact unit, including marker, decision and
proof records. All batch / goal / retraction decisions share the journal lock.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, replace
from copy import deepcopy
from typing import Any, Callable, Sequence
from ah.core.journal import JournalChannel, JournalIntegrityError
from ah.core.operations import AHCore
from ah.core.persistence import JsonPersistence
from ah.config import PersistenceSettings
from .addressing import candidate_id
from .canonical_ledger import CanonicalLedger, KnowledgeIdentityError, digest, simultaneous
from .support_som import FACT_GROUNDS
from .store_interface import AssertionStatus, CommitDecision, CommitResult, JournalRecord, MaterializationMarker, RecoveryReport, Store, StoreOp, TerminalOutcome
from .write_permissions import WriteRole, authorize_plan, authorize_write, require_writer, WritePermissionError, _FORMALIZATION


class StaleDraft(RuntimeError):
    pass


def revalidate_on_change(operation):
    from functools import wraps
    @wraps(operation)
    def retry(self, *args, **kwargs):
        try:
            return operation(self, *args, **kwargs)
        except StaleDraft:
            with self._locked_read():
                return operation(self, *args, **kwargs)
    return retry


class AHStoreAdapter(Store):
    def __init__(self, store: Any, journal: JournalChannel, core: Any = None):
        self._store, self._journal = store, journal
        self._core = core or AHCore(store)
        self._codec = JsonPersistence(journal.path.with_suffix('.snapshot'), PersistenceSettings())
        self._op_handlers: dict[str, Callable] = {}
        from .graph_ops import GRAPH_HANDLERS
        self._op_handlers.update(GRAPH_HANDLERS)
        from .rx_observability import ExperienceIndex
        self._rx_index = ExperienceIndex()
        self.last_rx_diagnostics = ()
        self._core._formalizer_adapter = self
        self.recover_from_head(drain_pending=False)

    @property
    def ledger(self):
        return CanonicalLedger(self._store._state.formalizer_state,core=self._core)

    def prove_node(self,uid,*,point=None,window=None,budget=None):
        from .goal_queries import prove_node
        with self._journal.atomic(), self._store._lock:
            self._refresh()
            diagnostics=prove_node(self,uid,point=point,window=window,budget=budget) or ()
            return {**self.ledger.query_proposition(uid,point=point,window=window),'diagnostics':list(diagnostics)}

    def query_template(self,template_uid,known_roles,*,point=None,window=None,budget=None):
        from .goal_queries import prove_instances
        roles={getattr(k,'value',k):getattr(v,'uid',v) for k,v in known_roles.items()}
        with self._journal.atomic(), self._store._lock:
            self._refresh()
            budget=budget if budget is not None else [4096]
            diagnostics=prove_instances(self,template_uid,roles,point=point,window=window,budget=budget) or ()
            result={'answer':'UNKNOWN','conflict_ref':[],'managed':False,'diagnostics':list(diagnostics)}
            for n in self._store.find_hypernodes_by_template(template_uid):
                budget[0]-=1
                if budget[0]<0:
                    result['diagnostics']=sorted(set(result['diagnostics'])|{'COMPUTATION_LIMIT'}); return result
                spec=self.ledger.data['nodes'].get(n.uid)
                if spec is None: continue
                result['managed']=True
                actual=spec.get('proposition',{}).get('actants',{})
                if any(actual.get(k)!=v for k,v in roles.items()): continue
                answer=self.prove_node(n.uid,point=point,window=window,budget=budget)
                result['diagnostics']=sorted(set(result['diagnostics'])|set(answer.get('diagnostics',())))
                result['conflict_ref']=sorted(set(result['conflict_ref'])|set(answer['conflict_ref']))
                if answer['answer']=='YES' or answer['answer']=='NO' and actual==roles:
                    result.update(answer=answer['answer'],node_ref=n.uid,evidence_ref=answer.get('evidence_ref',n.uid))
                    return result
            return result

    def register_op_handler(self, op_type, handler, *, writer=None):
        require_writer(writer, WriteRole.FORMALIZATION)
        self._op_handlers[op_type] = handler

    def read_cache(self, stage, resource_snapshot):
        if stage not in {'T1','T2','T3'}: raise ValueError('RX_STAGE_INVALID')
        return self.read_cache_snapshot(resource_snapshot)[stage]

    def read_cache_snapshot(self, resource_snapshot, *, lexical_keys=None, limit=4096):
        """Freeze all stage reads against one canonical AH snapshot."""
        with self._journal.atomic(),self._store._lock:
            if type(limit) is not int or not 1 <= limit <= 100000: raise ValueError('RX_LIMIT_INVALID')
            self._refresh(); ledger=self.ledger
            self._rx_index.build(ledger.data['rx_cache'],self._store._state.formalizer_state.get('wal_seq',0))
            rows, diagnostics = self._rx_index.read(ledger,resource_snapshot,lexical_keys,limit)
            self.last_rx_diagnostics = tuple(diagnostics)
            return rows

    def experience_metrics(self):
        with self._journal.atomic(), self._store._lock:
            return self._rx_index.report()

    def append_journal(self, channel, record, *, writer=None):
        if channel == "canonical" or record.payload.get("kind") in {"canonical_unit", "terminal"}:
            raise WritePermissionError("DIRECT_CANONICAL_WRITE")
        if record.payload.get("kind") == "BATCH":
            require_writer(writer, WriteRole.FORMALIZATION)
        return self._journal.append(channel, dict(record.payload), run_id=record.run_id)

    def read_decision(self, key):
        from .decision_index import read_decision
        self._refresh()
        return read_decision(self._journal, key, self.ledger.data)

    def read_global_head(self):
        return self._journal.read_global_head()

    def scan_unprocessed(self, after_seq=0):
        return tuple(JournalRecord(r['channel'],r.get('run_id',''),dict(r['payload']),r['seq']) for r in self._journal.scan_unprocessed(after_seq))

    def _refresh(self):
        current = self._store._state.formalizer_state.get('wal_seq',0)
        if current>self._journal.read_global_head():
            raise JournalIntegrityError('INTEGRITY_ERROR: snapshot is ahead of its journal')
        for r in self._journal.scan_unprocessed(current, payload_kinds={'canonical_unit'}):
            p=r['payload']
            if p.get('kind') != 'canonical_unit':
                continue
            if digest(p['snapshot']) != p['snapshot_hash']:
                raise JournalIntegrityError('INTEGRITY_ERROR: canonical unit checksum mismatch')
            if p.get("previous_seq", current) != current:
                raise JournalIntegrityError("INTEGRITY_ERROR: discontinuous canonical history")
            if "unit_hash" in p and digest({k:v for k,v in p.items() if k != "unit_hash"}) != p["unit_hash"]:
                raise JournalIntegrityError("INTEGRITY_ERROR: changed transaction")
            restored = self._codec.import_payload(p['snapshot'], uid_generator=self._core.uid).core
            CanonicalLedger(restored.store._state.formalizer_state).validate_audit()
            data = restored.store._state.formalizer_state
            saved = data.get("decisions", {}).get(p["tx_ref"])
            if saved is not None or p["tx_ref"] in data.get("markers", {}).values():
                if p.get("decision") is None:
                    raise JournalIntegrityError("INTEGRITY_ERROR: applied batch without decision")
            if p.get("decision") is not None:
                if digest(saved) != digest(p["decision"]):
                    raise JournalIntegrityError("INTEGRITY_ERROR: decision differs from committed transaction")
                verify_batch(self._journal, p["decision"], r["seq"])
            current = r["seq"]
            restored.store._state.formalizer_state['wal_seq']=current
            self._store.replace_from(restored.store)
            self._core.supports.replace_from(restored.supports)
        self.ledger.validate_audit()

    @contextmanager
    def _locked_read(self):
        with self._journal.atomic(), self._store._lock:
            self._refresh()
            yield self._core

    @contextmanager
    def canonical_read(self):
        with self._locked_read():
            yield self._draft()

    @contextmanager
    def canonical_transaction(self, tx_ref, *, writer=None):
        require_writer(writer, WriteRole.FORMALIZATION)
        with self._locked_read():
            draft = self._draft()
            initial = digest(self._codec.export(draft))
            yield draft
            if initial == digest(self._codec.export(draft)):
                self._refresh()
                self.ledger.validate_audit()
                return
            self._write_unit(draft, tx_ref=tx_ref)

    @revalidate_on_change
    def apply_transaction(self, tx_ref, operation, *, writer=None):
        with self.canonical_transaction(tx_ref, writer=writer) as draft:
            return operation(draft)

    def _draft(self):
        return AHCore(self._store.clone(),self._core.uid,self._core.supports.clone(),self._core.function_registry)

    def _write_unit(self, draft, *, tx_ref, decision=None, terminal=None, extra=None):
        # The live graph is untouched until this single durable unit exists.
        CanonicalLedger(draft.store._state.formalizer_state).validate_audit()
        payload=self._codec.export(draft)
        expected = draft.store._state.formalizer_state.get("wal_seq", 0)
        if expected != self._store._state.formalizer_state.get("wal_seq", 0) or self._journal.scan_unprocessed(expected, payload_kinds={"canonical_unit"}):
            self._refresh()
            raise StaleDraft("STALE_PLAN: canonical state advanced")
        unit = dict(kind="canonical_unit", tx_ref=tx_ref, snapshot=payload, snapshot_hash=digest(payload),
                    decision=decision, terminal=terminal, extra=extra, previous_seq=expected)
        unit["unit_hash"] = digest(unit)
        seq=self._journal.append("canonical", unit)
        draft.store._state.formalizer_state['wal_seq']=seq
        self._store.replace_from(draft.store)
        self._core.supports.replace_from(draft.supports)
        return seq

    def _terminal_records(self):
        out={}
        for r in self._journal.scan_unprocessed(0, payload_kinds={'canonical_unit','terminal'}):
            p=r['payload']
            t=p.get('terminal') if p.get('kind')=='canonical_unit' else p if p.get('kind')=='terminal' else None
            if t:
                aid=t['assertion_id']
                if aid in out and out[aid]['outcome']!=t['outcome']:
                    raise JournalIntegrityError('INTEGRITY_ERROR: conflicting terminal outcomes')
                out[aid]=t
        return out

    def pending_batches(self):
        terminals=self._terminal_records()
        committed=set(self.ledger.data['decisions'])
        found={}
        for r in self._journal.scan_unprocessed(0, payload_kinds={'BATCH'}):
            p=r['payload']
            if p.get('kind')=='BATCH' and 'batch:'+p['batch_hash'] not in terminals and p['batch_hash'] not in committed:
                found.setdefault(p['batch_hash'],r)
        return sorted(found.values(),key=lambda r:r['seq'])

    def _excluded(self, ops, ledger, *, precheck_only=False):
        from .canonical_ledger import incompatible
        fragments=[op.payload for op in ops if op.op_type=='DECLARE_FRAGMENT']
        conflicts=[]; paths=ledger.paths()
        for f in fragments:
            for node,spec in ledger.data['nodes'].items():
                committed={**spec,'node_ref':node}
                if spec.get('function_id')=='NOT':
                    committed['proposition']=ledger.data['nodes'].get(spec['operands'][0],{}).get('proposition')
                rule=incompatible(f,committed,f.get('incompatibility_rules',()))
                if rule is None: continue
                for sid,s in ledger.data['supports'].items():
                    if s['conclusion_ref']!=node or sid not in paths: continue
                    if hasattr(self, 'inference_view') and f.get('discourse_scope', 'default') != s.get('discourse_scope', 'default'):
                        continue
                    aa=[a for a in ledger.data['assertions'].values() if a['support_record_id']==sid and ledger.evidence_live({'record_id':a['assertion_id']})]
                    if not aa and not f.get('region'):
                        conflicts.append((f,None,{'kind':'COMMITTED','record_id':sid},node,rule))
                    for assertion in aa:
                        if simultaneous(f.get('region'),assertion['region']):
                            conflicts.append((f,None,{'kind':'COMMITTED','record_id':assertion['assertion_id']},node,rule))
        ordered=sorted(fragments,key=lambda f:(f['fragment_id'],f['node_ref']))
        for i,a in enumerate(ordered):
            for b in ordered[i+1:]:
                rule=incompatible(a,b,a.get('incompatibility_rules',()))
                same_witness=a.get('witness_ref') and a.get('witness_ref')==b.get('witness_ref')
                if rule and (same_witness or simultaneous(a.get('region'),b.get('region'))):
                    conflicts.append((a,b,None,None,rule))
        if precheck_only:
            return [{'fragment_ref':a['fragment_id'],
                     'observed_conflict_with':({'fragment_ref':b['fragment_id']} if b else committed),
                     'rule_id':rule} for a,b,committed,node,rule in conflicts]
        excluded=set(); evidence=[]
        for fa,fb,committed,node,rule in conflicts:
            candidates=[]
            for value in (fa,fb):
                if value is None: continue
                excluded.add(value['fragment_id']); value=deepcopy(value)
                value["candidate_record_id"] = candidate_id(
                    value["source_tag"], "FRAGMENT", value.get("source_spans", []),
                    "DECLARE_FRAGMENT", value
                )
                candidates.append(value)
            refs=[{'kind':'CANDIDATE','record_id':c['candidate_record_id']} for c in candidates]
            if committed: refs.append(committed)
            rid='report:'+digest(sorted(e['record_id'] for e in refs))
            evidence.append({'kind':'CANDIDATE_CANDIDATE' if fb else 'CANDIDATE_COMMITTED','candidates':candidates,'report_id':rid,'evidence_refs':refs,'node_refs':[node] if node else [],'rule_id':rule})
        return excluded,evidence

    def gate_precheck(self, batch_hash, plan_ops, *, run_id):
        """Durable diagnostics only: no candidates, reports or plan filtering."""
        with self._journal.atomic(), self._store._lock:
            self._refresh()
            previous=[r['payload']['precheck_id'] for r in self._journal.scan_unprocessed(0, payload_kinds={'GATE_PRECHECK'})
                      if r['payload'].get('kind')=='GATE_PRECHECK'
                      and r['payload'].get('batch_hash')==batch_hash]
            if previous: return tuple(previous)
            refs=[]
            for item in self._excluded(plan_ops,self.ledger,precheck_only=True):
                ref='precheck:'+digest([batch_hash,item])
                if ref in refs: continue
                self._journal.append('resolution_log',{'kind':'GATE_PRECHECK',
                    'precheck_id':ref,'batch_hash':batch_hash,**item},run_id=run_id)
                refs.append(ref)
            return tuple(refs)

    def _reports(self, ledger, evidence):
        for e in evidence:
            for c in e['candidates']:
                oid=digest(c['source_tag'])
                observation=ledger.data['observations'].setdefault(oid,{'source_tag':c['source_tag'],'status':'LIVE'})
                saved = ledger.data['candidates'].setdefault(c['candidate_record_id'],{**deepcopy(c),'status':observation['status']})
                if digest({k:v for k,v in saved.items() if k != "status"}) != digest(c):
                    raise JournalIntegrityError("INTEGRITY_ERROR: conflicting candidate record")
            ledger.data['reports'].setdefault(e['report_id'],deepcopy(e))

    def _apply(self, draft, ops):
        ledger=CanonicalLedger(draft.store._state.formalizer_state)
        applied=[]; events=[]
        for op in ops:
            p=dict(op.payload)
            if op.op_type=='DECLARE_FRAGMENT':
                ledger.data['observations'].setdefault(digest(p['source_tag']),{'source_tag':p['source_tag'],'status':'LIVE'})
                continue
            if op.op_type=='ADD_ROOT_SUPPORT' or op.op_type=='ADD_DERIVED_SUPPORT':
                if p['conclusion_ref'] not in ledger.data['nodes']: raise ValueError('SUPPORT_CONCLUSION_MISSING')
                from ah.core.validation import validate_closed_formula
                validate_closed_formula(draft.store, draft.ref(p["conclusion_ref"]))
                if op.op_type == 'ADD_ROOT_SUPPORT':
                    if p.get('kind') != 'ROOT' or p.get('ground_type') not in FACT_GROUNDS or not p.get('source_tag'):
                        raise KnowledgeIdentityError('INVALID_FACT_GROUND')
                elif p.get('kind') != 'DERIVED':
                    raise KnowledgeIdentityError('DERIVATION_FORM_MISMATCH')
                if p['kind']=='ROOT' and ledger.data['observations'].get(digest(p['source_tag']),{}).get('status','LIVE')!='LIVE':
                    raise ValueError('STALE_PLAN: observation is no longer live')
                if p['kind']=='DERIVED':
                    if op.op_type!='ADD_DERIVED_SUPPORT' or any(r not in ledger.paths() for r in p.get('premise_support_refs',())): raise ValueError('GOAL_PREMISES_STALE')
                    if p.get('rule_id')=='AND_ELIMINATION':
                        roots=[ledger.data['nodes'][ledger.data['supports'][r]['conclusion_ref']] for r in p['premise_support_refs']]
                        formula=p.get('formula_ref',p['conclusion_ref'])
                        if len(roots)!=1 or roots[0].get('function_id')!='AND' or formula not in roots[0]['operands']: raise ValueError('DERIVATION_FORM_MISMATCH')
                        if ledger.data['nodes'][p['conclusion_ref']].get('content_key')!=ledger.data['nodes'][formula].get('content_key'): raise ValueError('DERIVATION_FORM_MISMATCH')
                    elif p.get('rule_id') not in {'OR_ELIMINATION','FORALL_INST','MODUS_PONENS'} or not p.get('goal_run_id'): raise ValueError('DERIVATION_RULE_INVALID')
                new=p['record_id'] not in ledger.data['supports']
                ledger.add_support(p)
                if new: events.append({'node_id':p['conclusion_ref'],'type':'SUPPORT_ADDED','support_id':p['record_id']})
            elif op.op_type=='ADD_TIME_ASSERTION':
                try:
                    ledger.add_assertion(p)
                except ValueError as exc:
                    if str(exc) in {'TIME_ASSERTION_SUPPORT_MISMATCH','TIME_ASSERTION_PROVENANCE_INVALID'}:
                        raise JournalIntegrityError('INTEGRITY_ERROR: '+str(exc)) from exc
                    raise
            elif op.op_type=='SUPERSEDE_VERSION':
                continue  # Applied once, before final admission, on this draft.
            elif op.op_type=='LINK_OPEN_TEMPLATE':
                source,target=p['source_t_ref'],p['canonical_t_ref']
                if not p.get('evidence_refs') or not p.get('trigger_ref') or not p.get('resource_snapshot'):
                    raise ValueError('MIGRATION_LINK_INVALID')
                old_nodes={uid for uid,node in ledger.data['nodes'].items()
                           if node.get('template_ref')==source and node.get('semantic_status')=='UNLINKED'}
                old_supports=[s for s in ledger.data['supports'].values()
                              if s['conclusion_ref'] in old_nodes and s.get('source_tag')==p['source_tag']]
                new_nodes={uid for uid,node in ledger.data['nodes'].items()
                           if node.get('template_ref')==target and node.get('semantic_status')=='KNOWN'}
                new_supports=[s for s in ledger.data['supports'].values()
                              if s['conclusion_ref'] in new_nodes and s.get('source_tag')==p['replacement_tag']]
                if not old_supports or not new_supports or not draft.store.has_uid(target) or draft.store.kind_of(target).value!='T':
                    raise ValueError('MIGRATION_LINK_INVALID')
                record={k:v for k,v in p.items() if k!='op_id'}
                old=ledger.data['open_template_links'].get(p['link_id'])
                if old is not None and old!=record: raise ValueError('INTEGRITY_ERROR: migration link changed')
                ledger.data['open_template_links'].setdefault(p['link_id'],record)
            elif op.op_type=='WRITE_COMMITTED_RX':
                if p['support_record_id'] not in ledger.paths() or not set(p['stages'])<={'T1','T2','T3'}:
                    raise ValueError('RX_COMMIT_GROUND_INVALID')
                old=ledger.data['rx_cache'].get(p['record_id'])
                if old and old!={**p,'status':'LIVE'}: raise ValueError('INTEGRITY_ERROR: RX record changed')
                ledger.data['rx_cache'].setdefault(p['record_id'],{**p,'status':'LIVE'})
            elif op.op_type=='SET_IDENTITY_BINDING':
                event=p.get('binding_kind')=='EVENT_REFERENCE'
                group=(p.get('binding_kind') in {'GROUP_REFERENCE','NOMINAL_GROUP_ANCHOR'} or
                       p.get('binding_kind')=='NOMINAL_REFERENCE' and p.get('reference_kind')=='GROUP')
                target=p['target_ref']
                if not draft.store.has_uid(target) or draft.store.kind_of(target).value not in ({'N','G'} if event else {'K'} if group else {'M'}):
                    raise ValueError('REFERENCE_BINDING_TYPE_INVALID')
                if group and ((p.get('binding_kind')!='NOMINAL_GROUP_ANCHOR' and not p.get('interpretation_decision_ref'))
                              or len(set(p.get('member_refs',())))<2
                              or target!='K:'+digest(sorted(set(p['member_refs'])))):
                    raise ValueError('GROUP_REFERENCE_GROUND_INVALID')
                if group and sorted(m.uid for m in draft.store.get_element_any_domain(target).members)!=sorted(set(p['member_refs'])):
                    raise ValueError('GROUP_REFERENCE_MEMBERS_MISMATCH')
                from .spatial_entities import validate_binding as validate_spatial_binding
                validate_spatial_binding(p,ledger,draft.store,self._journal)
                from .nominal_group_source import validate as validate_group_anchor
                validate_group_anchor(p,ledger)
                from .nominal_reference_binding import validate as validate_nominal_reference
                validate_nominal_reference(p,ledger,self._journal,draft.store)
                from .narrative_group_plan import validate_binding as validate_member
                validate_member(p,ledger,self._journal)
                if p.get('binding_kind')=='UNRESOLVED_NOMINAL':
                    meta=draft.store.get_element_any_domain(target).meta.get('referential_placeholder',{})
                    if (meta.get('constraint')!=p.get('reference_constraint') or meta.get('mention_ref')!=p['mention_ref']
                            or meta.get('source_tag')!=p['source_tag']):
                        raise ValueError('REFERENTIAL_PLACEHOLDER_BINDING_INVALID')
                if event and (not p.get('premise_support_refs')
                              or any(ledger.data['supports'].get(sid,{}).get('conclusion_ref')!=target for sid in p['premise_support_refs'])
                              or ledger.data['nodes'].get(target,{}).get('temporal_mode') not in {'EVENT','PROCESS','TRANSITION'}):
                    raise ValueError('EVENT_REFERENCE_GROUND_INVALID')
                old=ledger.data['bindings'].get(p['binding_id'])
                if old and old!={**p,'status':'LIVE'}: raise ValueError('IDENTITY_CONFLICT')
                ledger.data['bindings'].setdefault(p['binding_id'],{**p,'status':'LIVE'})
            elif op.op_type=='MATERIALIZE_USAGE_LINK':
                if any(not draft.store.has_uid(p[k]) or draft.store.kind_of(p[k]).value not in {'N','G'} for k in ('node_ref','parent_ref')):
                    raise ValueError('USAGE_LINK_REF_INVALID')
                p.setdefault('status','LIVE')
                if p['kind']=='OPERATOR':
                    parent=ledger.data['nodes'].get(p['parent_ref'],{})
                    position=p.get('position')
                    if not isinstance(position,int) or position<0 or position>=len(parent.get('operands',())) or parent['operands'][position]!=p['node_ref']: raise ValueError('USAGE_LINK_SLOT_INVALID')
                    p['source']='STRUCTURE'
                elif p['kind']=='NOMINAL':
                    from .nominal_usage import validate
                    validate(p,ledger,draft.store)
                elif p['kind']!='ATTITUDE' or not p.get('source_tag') or p.get('attitude') not in {'QUOTED','EMBEDDED','HYPOTHETICAL','UNKNOWN'} or ledger.data['nodes'][p['parent_ref']].get('actants',{}).get(p.get('position'))!=p['node_ref']: raise ValueError('USAGE_LINK_INVALID')
                from .structural_content_time import validate as validate_content_time
                validate_content_time(p)
                old=ledger.data['usage_links'].get(p['link_id'])
                if old and old!=p: raise ValueError('INTEGRITY_ERROR: usage identity changed')
                ledger.data['usage_links'].setdefault(p['link_id'],p)
            else:
                if op.op_type not in {'ENSURE_ENTITY','ENSURE_TEMPLATE','ENSURE_NODE','ENSURE_FUNCTION','ENSURE_GROUP','ENSURE_LINK','ENSURE_LEXICAL_FORMS'}: raise ValueError('LEGACY_MUTATION_NOT_ALLOWED:'+op.op_type)
                handler=self._op_handlers.get(op.op_type)
                if handler is None: raise ValueError('UNKNOWN_MUTATION_OPERATION:'+op.op_type)
                uid=handler(draft,p)
                if uid:
                    applied.append(uid)
                    if op.op_type in {'ENSURE_NODE','ENSURE_FUNCTION'}:
                        old=ledger.data['nodes'].get(uid)
                        spec={k:v for k,v in p.items() if k not in {'weight'}}
                        if old and old.get('content_key')!=spec.get('content_key'): raise KnowledgeIdentityError('INTEGRITY_ERROR: changed node content')
                        ledger.data['nodes'].setdefault(uid,spec)
        return tuple(applied),events

    @revalidate_on_change
    def commit_transaction(self, plan_ops: Sequence[StoreOp], marker: MaterializationMarker, decision: CommitDecision, *, writer=None):
        require_writer(writer, WriteRole.FORMALIZATION)
        plan_ops = tuple(plan_ops)
        authorize_plan(WriteRole.FORMALIZATION, plan_ops)
        with self._journal.atomic(), self._store._lock:
            self._refresh()
            terminals=self._terminal_records(); aid='batch:'+decision.batch_hash
            if digest([asdict(o) for o in plan_ops])!=decision.ops_digest: raise JournalIntegrityError('INTEGRITY_ERROR: plan digest mismatch')
            if decision.marker != marker:
                raise JournalIntegrityError("INTEGRITY_ERROR: foreign marker")
            if aid in terminals:
                return CommitResult(self.read_global_head(),(),TerminalOutcome(terminals[aid]['outcome']),True)
            marker_key=digest(asdict(marker))
            previous=self.ledger.data['markers'].get(marker_key)
            if previous:
                if previous!=decision.batch_hash:
                    # A second plan presented by the canonical owner for an
                    # already committed pair is a replay integrity failure,
                    # rather than an ordinary competing-run admission loss.
                    owners=[r['payload'] for r in self._journal.scan_unprocessed(0, payload_kinds={'run_bind'})
                            if r['payload'].get('kind')=='run_bind'
                            and r['payload'].get('observation_id')==marker.observation_id
                            and r['payload'].get('version')==marker.interpretation_version]
                    if owners and all(p['owner']==decision.run_id for p in owners):
                        self._journal.append('resolution_log',{'kind':'InvestigationReport',
                            'code':'INTEGRITY_ERROR','reason':'COMMITTED_PAIR_HASH_MISMATCH',
                            'observation_id':marker.observation_id,'version':marker.interpretation_version,
                            'marker_hash':previous,'caller_hash':decision.batch_hash},run_id=decision.run_id)
                        raise JournalIntegrityError('INTEGRITY_ERROR: committed pair hash mismatch')
                    self._append_terminal(aid,TerminalOutcome.REJECTED_COMMIT_ELIGIBILITY,'pair already committed')
                    return CommitResult(self.read_global_head(),(),TerminalOutcome.REJECTED_COMMIT_ELIGIBILITY)
                self._append_terminal(aid,TerminalOutcome.APPLIED)
                return CommitResult(self.read_global_head(),(),TerminalOutcome.APPLIED,True)
            pending=self.pending_batches()
            match=next((r for r in pending if r['payload']['batch_hash']==decision.batch_hash),None)
            if match is None: raise ValueError('BATCH_NOT_JOURNALED')
            owners=[r['payload'] for r in self._journal.scan_unprocessed(0, payload_kinds={'run_bind'})
                    if r['payload'].get('kind')=='run_bind'
                    and r['payload'].get('observation_id')==marker.observation_id
                    and r['payload'].get('version')==marker.interpretation_version]
            if not owners or any(p['owner']!=decision.run_id for p in owners):
                self._append_terminal(aid,TerminalOutcome.REJECTED_COMMIT_ELIGIBILITY,'RUN_BINDING_FOREIGN_OWNER')
                return CommitResult(self.read_global_head(),(),TerminalOutcome.REJECTED_COMMIT_ELIGIBILITY)
            if digest([asdict(o) for o in plan_ops])!=decision.ops_digest or digest(match['payload']['ops'])!=digest([asdict(o) for o in plan_ops]):
                raise JournalIntegrityError('INTEGRITY_ERROR: journaled plan changed')
            if digest(match["payload"]["decision"]) != digest(asdict(decision)):
                raise JournalIntegrityError("INTEGRITY_ERROR: decision differs from plan")
            if pending[0]['seq']!=match['seq']:
                return CommitResult(match['seq'],(),TerminalOutcome.PENDING_ADMISSION_ORDER)
            source = [marker.observation_id, marker.interpretation_version]
            if any(op.op_type in {'DECLARE_FRAGMENT', 'ADD_ROOT_SUPPORT'} and op.payload.get('source_tag') != source
                   for op in plan_ops):
                outcome = TerminalOutcome.REJECTED_COMMIT_ELIGIBILITY
                seq = self._append_terminal(aid, outcome, 'IDENTITY_CONFLICT: different observation')
                return CommitResult(seq, (), outcome)
            draft=self._draft(); ledger=CanonicalLedger(draft.store._state.formalizer_state); before=ledger.copy()
            admission = self.inference_view(ledger) if hasattr(self, 'inference_view') else ledger
            stale=any(o.op_type=='SET_IDENTITY_BINDING' and any(p not in admission.paths() for p in o.payload.get('premise_support_refs',())) for o in plan_ops)
            stale |= any(o.op_type=='ADD_ROOT_SUPPORT' and any(p not in admission.paths() for p in o.payload.get('reading_support_refs',())) for o in plan_ops)
            stale |= any(o.op_type=='ENSURE_ENTITY' and o.payload.get('reference_existing') and not self.has_uid(o.payload['uid']) for o in plan_ops)
            stale |= any(o.op_type=='ADD_ROOT_SUPPORT' and ledger.data['observations'].get(digest(o.payload['source_tag']),{}).get('status','LIVE')!='LIVE' for o in plan_ops)
            if decision.outcome==TerminalOutcome.STALE_SUPERSEDED or stale:
                self._append_terminal(aid,TerminalOutcome.STALE_SUPERSEDED,'STALE_PLAN')
                return CommitResult(self.read_global_head(),(),TerminalOutcome.STALE_SUPERSEDED)
            paths=ledger.paths()
            for op in plan_ops:
                if op.op_type!='LINK_OPEN_TEMPLATE': continue
                p=op.payload
                if not p.get('evidence_refs') or any(sid not in paths or ledger.data['supports'][sid].get('source_tag')!=p.get('source_tag') for sid in p['evidence_refs']):
                    self._append_terminal(aid,TerminalOutcome.STALE_SUPERSEDED,'MIGRATION_EVIDENCE_STALE')
                    return CommitResult(self.read_global_head(),(),TerminalOutcome.STALE_SUPERSEDED)
            retire=[o.payload for o in plan_ops if o.op_type=='SUPERSEDE_VERSION']
            retirement_events=[]
            for p in retire:
                if (not p.get('trigger_ref') or p.get('replacement_tag')!=[marker.observation_id,marker.interpretation_version]
                    or (not (hasattr(self,"valid_replacement") and self.valid_replacement(p)) if p.get("addressed_edit")
                        else p['source_tag'][0]!=marker.observation_id or not 0<p['source_tag'][1]<marker.interpretation_version)
                    or ledger.data['observations'].get(digest(p['source_tag']),{}).get('status')!='LIVE'):
                    self._append_terminal(aid,TerminalOutcome.STALE_SUPERSEDED,'MIGRATION_SOURCE_STALE')
                    return CommitResult(self.read_global_head(),(),TerminalOutcome.STALE_SUPERSEDED)
                retirement_events.extend(ledger.supersede(p['source_tag']))
            if any(o.op_type=='SET_IDENTITY_BINDING' and any(p not in ledger.paths() for p in o.payload.get('premise_support_refs',())) for o in plan_ops):
                self._append_terminal(aid,TerminalOutcome.STALE_SUPERSEDED,'MIGRATION_BINDING_STALE')
                return CommitResult(self.read_global_head(),(),TerminalOutcome.STALE_SUPERSEDED)
            # Retired own-version facts cannot conflict with their replacement.
            # The draft is discarded on complete rejection or any apply error.
            excluded,evidence=self._excluded(plan_ops,ledger)
            all_fragments=set(decision.committed)
            admitted=all_fragments-excluded
            outcome=TerminalOutcome.APPLIED if admitted else TerminalOutcome.REJECTED_CONFLICT_ADMISSION
            D=asdict(replace(decision,outcome=outcome,committed=tuple(sorted(admitted)),excluded=tuple(sorted(excluded)),excluded_evidence=tuple(evidence)))
            D['outcome']=outcome.value
            if not admitted:
                draft=self._draft(); ledger=CanonicalLedger(draft.store._state.formalizer_state)
                self._reports(ledger,evidence)
                ledger.refresh(before,decision.batch_hash,self.read_global_head()+1)
                t={'assertion_id':aid,'outcome':outcome.value,'excluded_evidence':evidence,
                   'precheck_refs':list(decision.precheck_refs)}
                seq=self._write_unit(draft,tx_ref=decision.batch_hash,terminal=t)
                return CommitResult(seq,(),outcome)
            selected=[o for o in plan_ops if set(o.fragment_refs)&admitted]
            required={d for o in selected for d in o.deps}
            while True:
                more=[o for o in plan_ops if o.payload.get('op_id') in required and o not in selected]
                if not more: break
                selected.extend(more); required.update(d for o in more for d in o.deps)
            keep={id(o) for o in selected}
            selected_ops = [op for op in plan_ops if id(op) in keep]
            try:
                applied, events = self._apply(draft, selected_ops)
            except KnowledgeIdentityError as exc:
                outcome = TerminalOutcome.REJECTED_COMMIT_ELIGIBILITY
                seq = self._append_terminal(aid, outcome, str(exc))
                return CommitResult(seq, (), outcome)
            from .scope_validation import validate_asserted_scopes
            validate_asserted_scopes(ledger)
            ledger.data['markers'][marker_key]=decision.batch_hash
            ledger.data['decisions'][decision.batch_hash]=D
            ledger.refresh(before,decision.batch_hash,self.read_global_head()+1,[*retirement_events,*events])
            seq=self._write_unit(draft,tx_ref=decision.batch_hash,decision=D)
            self._finish_batch(D)
            return CommitResult(seq,applied,outcome)

    def _finish_batch(self,D):
        aid='batch:'+D['batch_hash']
        if aid in self._terminal_records(): return
        draft=self._draft(); ledger=CanonicalLedger(draft.store._state.formalizer_state); before=ledger.copy()
        self._reports(ledger,D.get('excluded_evidence',()))
        ledger.refresh(before,D['batch_hash']+':terminal',self.read_global_head()+1)
        self._write_unit(draft,tx_ref=D['batch_hash']+':terminal',terminal={'assertion_id':aid,'outcome':D['outcome'],'committed':D.get('committed',[]),'excluded':D.get('excluded',[]),'precheck_refs':D.get('precheck_refs',[])})

    def append_terminal(self, assertion_id, outcome, reason='', *, writer=None):
        require_writer(writer, WriteRole.FORMALIZATION)
        return self._append_terminal(assertion_id, outcome, reason)

    def _append_terminal(self, assertion_id, outcome, reason=''):
        if outcome in {TerminalOutcome.PENDING_ADMISSION_ORDER,TerminalOutcome.RESOLUTION_ONLY}: raise ValueError('TRANSIENT_OUTCOME_NOT_TERMINAL')
        with self._journal.atomic():
            old=self._terminal_records().get(assertion_id)
            if old:
                if old['outcome']!=outcome.value: raise JournalIntegrityError('INTEGRITY_ERROR: terminal rewrite')
                return self.read_global_head()
            return self._journal.append('resolution_log',{'kind':'terminal','assertion_id':assertion_id,'outcome':outcome.value,'reason':reason})

    @revalidate_on_change
    def retract(self, assertion_id, new_status=AssertionStatus.SUPERSEDED, reason='', *, writer=None):
        require_writer(writer, WriteRole.REVISION)
        authorize_write(WriteRole.REVISION, 'RETRACT')
        with self._journal.atomic(),self._store._lock:
            self._refresh(); draft=self._draft(); ledger=CanonicalLedger(draft.store._state.formalizer_state); before=ledger.copy()
            if assertion_id in ledger.data['assertions']:
                if ledger.data['assertions'][assertion_id]['status'] != 'LIVE': return False
                events=ledger.retract(assertion_id=assertion_id)
            elif assertion_id in ledger.data['bindings']:
                events=ledger.retract(binding_id=assertion_id)
            elif assertion_id in ledger.data['supports']:
                s=ledger.data['supports'][assertion_id]
                if s['status']!='LIVE': return False
                s['status']='SUPERSEDED'; events=[{'node_id':s['conclusion_ref'],'type':'SUPPORT_RETRACTED','support_id':assertion_id}]
            else: raise JournalIntegrityError('INTEGRITY_ERROR: unknown retraction record '+str(assertion_id))
            tx='retraction:'+digest([assertion_id,reason,len(ledger.data['events'])])
            ledger.refresh(before,tx,self.read_global_head()+1,events)
            self._write_unit(draft,tx_ref=tx,extra={'kind':'RETRACTION','assertion_id':assertion_id,'reason':reason})
            return True

    @revalidate_on_change
    def retract_observation(self, observation_id, version, *, trigger_ref, writer=None):
        require_writer(writer, WriteRole.REVISION)
        authorize_write(WriteRole.REVISION, 'RETRACT_OBSERVATION')
        with self._journal.atomic(),self._store._lock:
            self._refresh(); draft=self._draft(); ledger=CanonicalLedger(draft.store._state.formalizer_state); before=ledger.copy()
            old=ledger.data['observations'].get(digest([observation_id,version]))
            if old and old['status']!='LIVE': return
            ledger.data['observations'].setdefault(digest([observation_id,version]),{'source_tag':[observation_id,version]})['status']='RETRACTED'
            events=ledger.retract(source_tag=[observation_id,version])
            tx='retraction:'+trigger_ref
            ledger.refresh(before,tx,self.read_global_head()+1,events)
            self._write_unit(draft,tx_ref=tx,extra={'kind':'RETRACTION','source_tag':[observation_id,version],'trigger_ref':trigger_ref})

    @revalidate_on_change
    def supersede_observation(self,observation_id,version,*,trigger_ref, writer=None):
        require_writer(writer, WriteRole.REVISION)
        authorize_write(WriteRole.REVISION, 'SUPERSEDE_OBSERVATION')
        with self._journal.atomic(),self._store._lock:
            self._refresh(); draft=self._draft(); ledger=CanonicalLedger(draft.store._state.formalizer_state); before=ledger.copy()
            oid=digest([observation_id,version]); old=ledger.data['observations'].get(oid)
            if old and old['status']!='LIVE': return
            events=ledger.supersede([observation_id,version])
            tx='supersede:'+trigger_ref
            ledger.refresh(before,tx,self.read_global_head()+1,events)
            self._write_unit(draft,tx_ref=tx,extra={'kind':'SUPERSEDE','source_tag':[observation_id,version],'trigger_ref':trigger_ref})

    @revalidate_on_change
    def retract_usage_link(self,link_id,*,trigger_ref, writer=None):
        require_writer(writer, WriteRole.REVISION)
        authorize_write(WriteRole.REVISION, 'RETRACT_USAGE_LINK')
        with self._journal.atomic(),self._store._lock:
            self._refresh(); draft=self._draft(); ledger=CanonicalLedger(draft.store._state.formalizer_state); before=ledger.copy()
            link=ledger.data['usage_links'][link_id]
            if link['kind']=='OPERATOR': raise ValueError('RETRACT_OPERATOR_LINK_FORBIDDEN')
            if link['status']!='LIVE': return
            link['status']='SUPERSEDED'; tx='usage-retraction:'+trigger_ref
            ledger.refresh(before,tx,self.read_global_head()+1)
            self._write_unit(draft,tx_ref=tx,extra={'kind':'USAGE_LINK_SUPERSEDED','link_id':link_id,'trigger_ref':trigger_ref})

    def close_report(self,report_id,*,trigger_ref,writer=None):
        require_writer(writer, WriteRole.REVISION)
        with self._journal.atomic(),self._store._lock:
            self._refresh(); draft=self._draft(); ledger=CanonicalLedger(draft.store._state.formalizer_state)
            if report_id not in ledger.data['reports']: raise KeyError(report_id)
            if report_id in ledger.data['closed_reports']: return
            tx='clarification:'+trigger_ref
            ledger.data['closed_reports'][report_id]={'report_id':report_id,'closed_by':'CLARIFICATION','tx_ref':tx}
            self._write_unit(draft,tx_ref=tx,extra={'kind':'REPORT_CLOSED','report_id':report_id,'closed_by':'CLARIFICATION','trigger_ref':trigger_ref})

    def rescan_conflicts(self,release,*,trigger_ref,writer=None):
        require_writer(writer, WriteRole.REVISION)
        from .canonical_ledger import incompatible
        with self._journal.atomic(),self._store._lock:
            self._refresh(); draft=self._draft(); ledger=CanonicalLedger(draft.store._state.formalizer_state); before=ledger.copy()
            evidence=[]
            for sid in sorted(ledger.paths()):
                support=ledger.data['supports'][sid]; uid=support['conclusion_ref']; node=ledger.data['nodes'][uid]
                spec={**node,'node_ref':uid}
                if node.get('function_id')=='NOT': spec['proposition']=ledger.data['nodes'].get(node['operands'][0],{}).get('proposition')
                dated=[a for a in ledger.data['assertions'].values() if a['support_record_id']==sid and ledger.evidence_live({'record_id':a['assertion_id']})]
                for a in dated or [None]: evidence.append((spec,{'kind':'COMMITTED','record_id':a['assertion_id'] if a else sid},a['region'] if a else None,a.get('witness_ref') if a else None))
            created=[]
            for i,(a,ea,wa,shared_a) in enumerate(evidence):
                for b,eb,wb,shared_b in evidence[i+1:]:
                    rule=incompatible(a,b,release.entries('IncompatibilityRules'))
                    if not rule or not (shared_a and shared_a==shared_b or simultaneous(wa,wb)): continue
                    rid='report:'+digest(sorted((ea['record_id'],eb['record_id'])))
                    if rid in ledger.data['reports']: continue
                    ledger.data['reports'][rid]={'report_id':rid,'evidence_refs':[ea,eb],'node_refs':[a['node_ref'],b['node_ref']],'rule_id':rule,'resource_snapshot':release.sha256,'trigger_ref':trigger_ref,'candidates':[]}
                    created.append(rid)
            tx='conflict-scan:'+trigger_ref
            ledger.refresh(before,tx,self.read_global_head()+1)
            self._write_unit(draft,tx_ref=tx,extra={'kind':'CONFLICT_RESCAN','trigger_ref':trigger_ref,'resource_snapshot':release.sha256,'report_ids':created})
            return tuple(created)

    def status_of(self, assertion_id):
        s=self.ledger.data['supports'].get(assertion_id)
        return AssertionStatus(s['status']) if s else None

    def reconcile_committed_pairs(self, pairs=()):
        """Validate materialization by the exact observation/version pair.

        A surviving older marker cannot prove a newer committed version. This
        checks both directions of the marker/COMMIT_DECISION correspondence;
        callers restoring a separate interpretation view may additionally
        supply its declared committed pairs. No repair or graph write occurs.
        """
        with self._journal.atomic(),self._store._lock:
            self._refresh()
            markers=self.ledger.data['markers']; decisions=self.ledger.data['decisions']
            for batch_hash,D in decisions.items():
                if D.get('outcome')!='APPLIED' or markers.get(digest(D['marker']))!=batch_hash:
                    raise JournalIntegrityError('INTEGRITY_ERROR: commit decision marker mismatch')
            for marker_key,batch_hash in markers.items():
                D=decisions.get(batch_hash)
                if D is None or digest(D['marker'])!=marker_key:
                    raise JournalIntegrityError('INTEGRITY_ERROR: materialization marker decision mismatch')
            for pair in pairs:
                if isinstance(pair,MaterializationMarker): pair=asdict(pair)
                if (not isinstance(pair,dict) or set(pair)!={'observation_id','interpretation_version'}
                        or not isinstance(pair['observation_id'],str)
                        or type(pair['interpretation_version']) is not int or pair['interpretation_version']<1):
                    raise ValueError('INVALID_COMMITTED_PAIR')
                if digest(pair) not in markers:
                    raise JournalIntegrityError('INTEGRITY_ERROR: declared committed pair has no marker')
            return True

    def recover_from_head(self, *, drain_pending=True):
        recovered=[]
        with self._journal.atomic(),self._store._lock:
            self._refresh()
            self.reconcile_committed_pairs()
            for D in list(self.ledger.data['decisions'].values()):
                if 'batch:'+D['batch_hash'] not in self._terminal_records():
                    self._finish_batch(D); recovered.append(('batch:'+D['batch_hash'],TerminalOutcome(D['outcome'])))
            if drain_pending:
                from .goal_channel import recover as recover_goals
                queue = list(self.pending_batches())
                queue.extend(self._journal.scan_unprocessed(0, payload_kinds={"GOAL_PENDING"}))
                for row in sorted(queue, key=lambda x:x["seq"]):
                    p = row["payload"]
                    if p["kind"] == "GOAL_PENDING":
                        recover_goals(self, (row,))
                        continue
                    raw = dict(p["decision"])
                    raw["marker"] = MaterializationMarker(**raw["marker"])
                    raw["outcome"] = TerminalOutcome(raw["outcome"])
                    self.commit_transaction([StoreOp(**o) for o in p["ops"]],raw["marker"],CommitDecision(**raw),writer=_FORMALIZATION)
        return RecoveryReport(tuple(recovered),self.read_global_head(),False)

    def has_uid(self, uid): return self._store.has_uid(uid)
    def get_element_any_domain(self, uid): return self._store.get_element_any_domain(uid)

def verify_batch(journal, decision, seq):
    key = decision["batch_hash"]
    entries = [r["payload"] for r in journal.scan_unprocessed(0, payload_kinds={"BATCH"})
               if r["seq"] < seq and r["payload"].get("batch_hash") == key]
    if not entries:
        raise JournalIntegrityError("INTEGRITY_ERROR: missing batch")
    batch = entries[0]
    plan = batch["decision"]
    if (digest(batch["ops"]) != decision["ops_digest"]
            or any(plan.get(k) != decision.get(k) for k in ("batch_hash", "ops_digest", "run_id", "marker"))
            or set(plan["committed"]) != set(decision["committed"]) | set(decision["excluded"])
            or set(decision["committed"]).intersection(decision["excluded"])):
        raise JournalIntegrityError("INTEGRITY_ERROR: inconsistent applied batch")
