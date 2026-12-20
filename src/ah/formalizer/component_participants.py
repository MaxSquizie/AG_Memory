"""Prepare/freeze and resolve omitted participants through addressable choices."""
from ah.formalizer.addressing import mention_entity_id
from .selection_evidence import selected_candidate
from copy import deepcopy
from .canonical_ledger import digest
from .component_policy import policy, compatible, _features, rejected
from .component_probe import _probe

def prepare_implicit(state, release):
    """Freeze finite candidate sets, including local unresolved chain anchors."""
    cfg=policy(release)
    if not cfg: return
    state.require_structures_open('IMPLICIT_ARGUMENTS')
    evidence={e.token_id:e for e in state.evidence}
    source=state.observation.get('source_id') or state.source_uid
    from .scope_boundaries import environments
    bound_environments=environments(state.frames)
    previous=[]
    for f in sorted(state.frames,key=lambda f:(f.source_range,f.frame_id)):
        if f.semantic.get('composition_decision'):
            from .clarifications import choice
            group=list(dict.fromkeys(a.semantic.get('composition_bundle_root',a.frame_id) for a in state.frames if a.semantic.get('composition_decision')==f.semantic['composition_decision']))
            selected=choice(state,f.semantic['composition_decision'],group)
            if selected is not None:
                f.semantic['structural_unresolved']=f.semantic.get('composition_bundle_root',f.frame_id)!=selected or bool(f.semantic['uncovered_token_refs'] or f.semantic.get('missing_required_roles'))
        for role,gap in ({} if f.semantic.get('structural_unresolved') else f.semantic.get('implicit_arguments',{})).items():
            plural=gap['features'].get('number')=='plur'
            options=[]
            # A narrative-centre hypothesis is not a second person. Before any
            # identity is established there is one anonymous introduction for
            # this gap; continuity must be selected through CHAIN or MEMORY.
            options.append({'candidate_id':'new:'+gap['gap_id'],'kind':'ANONYMOUS',
                'entity_ref':'M:implicit:'+digest([source,gap['gap_id']]),
                'participant_kind':'GROUP' if plural else ('INDIVIDUAL' if gap['features'].get('number')=='sing' else 'ENTITY'),
                'label':('Unidentified group for this clause, membership UNKNOWN; neither a particular antecedent nor narrator membership is supported for THIS clause' if plural else
                    'Unidentified referent for '+role+'; no antecedent established. Identity, animacy and unspecified number remain unknown. Does not identify the author/uploader or assert difference from other participants')})
            for earlier in previous:
                if earlier['end']>f.source_range[0] or f.source_range[0]-earlier['end']>cfg['context_chars']: continue
                if not compatible(gap['features'],earlier['features']): continue
                if earlier['kind']=='BOUND_VARIABLE':
                    if earlier['bound_var'] not in bound_environments.get(f.frame_id,()):continue
                    options.append({**earlier,'candidate_id':earlier['key'],
                        'label':'Same bound variable v'+str(earlier['bound_var'])+' as '+earlier['label']+
                            '; reuse the quantifier variable inside its whole scope, no entity or identity assertion'})
                    continue
                options.append({**earlier,'candidate_id':earlier['key'],
                    'label':'Same participant as '+earlier['label']+' (identity requires contextual evidence)'})
            # Equal entities from different paths remain one choice with unioned grounds.
            merged={}
            for opt in options:
                key=opt['candidate_id']
                if key in merged:
                    merged[key]['premise_support_refs']=sorted(set(merged[key].get('premise_support_refs',()))|set(opt.get('premise_support_refs',())))
                else: merged[key]=opt
            gap['options']=list(merged.values())
            gap['context_range']=[max(0,f.source_range[0]-cfg['context_chars']//2),f.source_range[1]]
            from .narrative_perspective import prepare as prepare_perspective
            prepare_perspective(state,gap,f,cfg)
            from .narrative_groups import add_local
            add_local(state,gap,[p for p in previous if p['kind']!='BOUND_VARIABLE'],release,f)
            if len(gap['options'])>cfg['max_candidates'] or gap['context_range'][1]-gap['context_range'][0]>cfg['context_chars']:
                gap['search_incomplete']=True
            previous.append({'key':gap['gap_id'],'kind':'CHAIN','gap_ref':gap['gap_id'],
                'features':gap['features'],'end':f.source_range[1],
                'label':'omitted '+role+' at '+str(f.source_range)+' ('+f.anchor_span+')'})
        # Rejected whole-clause alternatives must not leak their hypothetical
        # noun readings into later reference choices (e.g. a preposition as M).
        decision=state.decisions.get(f.semantic.get('composition_decision'))
        if selected_candidate(decision) is not None and f.semantic.get('composition_bundle_root',f.frame_id) not in decision.selected:
            continue
        for tid in f.argument_token_refs:
            unit=f.semantic.get('lexical_units',{}).get(tid,{})
            mention=unit.get('mention_ref',tid); ev=evidence[tid]
            if f.semantic.get('structural_unresolved') and any(v.pos!='NOUN' for v in ev.variants):
                continue
            selected_morph=f.semantic.get('morph_bindings',{}).get(tid)
            from .native_frontend import _frame_variants
            readings=_frame_variants(f,ev) if selected_morph and selected_morph.get('origin')=='CONTEXTUAL' else ev.variants
            variants=[v for v in readings if v.pos=='NOUN' and (not selected_morph or
                all(getattr(v,k)==selected_morph.get(k) for k in ('lemma','pos','number','gender')))]
            if not variants: continue  # pronoun resolution has its own closed question
            features=[{**_features(v),'animacy':next(iter(set(v.features)&{'anim','inan'}),None)} for v in variants]
            common={k:features[0][k] for k in features[0] if all(x.get(k)==features[0][k] for x in features)}
            if tid in f.semantic.get('bound_arguments',{}):
                previous.append({'key':'bound:'+mention,'kind':'BOUND_VARIABLE','mention_ref':mention,
                    'bound_var':f.semantic['bound_arguments'][tid],
                    'features':common,'end':f.source_range[1],'label':unit.get('surface',ev.span)+' at characters '+str(ev.start)+':'+str(ev.end)})
                continue
            previous.append({'key':'mention:'+mention,'kind':'MENTION','mention_ref':mention,
                'entity_ref':state.observation.get('entity_bindings',{}).get(mention) or mention_entity_id(state, mention),
                'anchor_label':unit.get('surface',ev.span), 'features':common,'end':f.source_range[1],
                'label':unit.get('surface',ev.span)+' at characters '+str(ev.start)+':'+str(ev.end)})


def resolve_implicit(state, release, selector):
    if not policy(release): return
    resolved=state.observation['implicit_bindings']={}
    for f in sorted(state.frames,key=lambda f:(f.source_range,f.frame_id)):
        if rejected(state,f):continue
        for role,gap in f.semantic.get('implicit_arguments',{}).items():
            if f.semantic.get('structural_unresolved') or gap.get('search_incomplete'):
                state.diag('IMPLICIT_ARGUMENT_UNRESOLVED',gap['gap_id']); continue
            options=gap['options']
            lo,hi=gap['context_range']
            from .narrative_perspective import current
            carrier=current(resolved) if gap.get('narrative_area',{}).get('continuity')=='SOURCE_CARRIER_V1' else None
            targets={o['candidate_id']:(resolved.get(o.get('gap_ref'),{}).get('entity_ref')
                if o['kind']=='CHAIN' else None if o['kind']=='NARRATIVE_GROUP' else carrier['entity_ref'] if o['kind']=='NARRATOR' and carrier else o.get('entity_ref')) for o in options}
            from .implicit_introduction import introduce_without_antecedent
            chosen=introduce_without_antecedent(state,gap)
            if chosen is None:
                from .reference_structure import implicit_inputs
                chosen=_probe(state,selector,release,gap['gap_id'],'implicit_argument',options,state.text,f.source_range,
                          inputs=implicit_inputs(state,f,role,options),
                          equivalent_targets=targets,
                          question=('Resolve the omitted '+role+' of the TARGET clause below, not of another clause in the context.\n'
                            +'Target clause: '+state.text[slice(*f.source_range)]+'\n'
                            +'Target predicate: '+f.anchor_span+'; source range: '+str(f.source_range)+'\n'
                            +'Grammatical features of omitted participant: '+str(gap['features'])+'\n'
                            +'Choose the reference supported for THIS omission. Grammatical compatibility or proximity alone does not establish identity. '
                            +'A group member is not the whole group. Use the target speech perspective, not the uploader identity. '
                            +'The anonymous option preserves an unspecified referent; it does not assert a new, different person. '
                            +'Later clauses may supply evidence. If several candidates fit, preserve the alternatives.'))
            if chosen is None:
                from .implicit_introduction import unresolved_group
                unknown=unresolved_group(state,gap)
                if unknown is not None:resolved[gap['gap_id']]=unknown
                continue
            opt=next(o for o in options if o['candidate_id']==chosen)
            if opt['kind']=='BOUND_VARIABLE':
                value={'bound_var':opt['bound_var'],'sort':'ENTITY','anchor_mention':opt['mention_ref']}
            elif opt['kind']=='NARRATIVE_GROUP':
                from .narrative_groups import resolved_group
                value=resolved_group(opt,resolved,gap)
                if value is None:
                    state.diag('IMPLICIT_CHAIN_UNRESOLVED',gap['gap_id']);continue
            elif opt['kind']=='NARRATOR' and carrier:
                value=deepcopy(carrier)
            elif opt['kind']=='CHAIN':
                target=resolved.get(opt['gap_ref'])
                if target is None:
                    state.diag('IMPLICIT_CHAIN_UNRESOLVED',gap['gap_id']); continue
                value=deepcopy(target)
            else:
                value={k:deepcopy(v) for k,v in opt.items() if k in {'entity_ref','participant_kind','premise_support_refs','anchor_binding_ref','context_decision_ref','perspective','perspective_source_range','narrative_scope_ref'}}
                if opt['kind']=='MEMORY':
                    value['premise_support_refs']=list(min(tuple(path) for path in opt['grounding_paths']))
                value['anonymous']=opt['kind'] in {'ANONYMOUS','NARRATOR','NARRATOR_SHIFT'}
                if opt['kind']=='MENTION': value['label']=opt['anchor_label']; value['anchor_mention']=opt['mention_ref']
            if 'bound_var' in value:
                from .scope_boundaries import environments
                if value['bound_var'] not in environments(state.frames).get(f.frame_id,()):
                    state.diag('QUANTIFIED_CONTROL_UNRESOLVED',gap['gap_id']);continue
            if any(v.get('entity_ref')==value.get('entity_ref') and value.get('entity_ref') is not None and not compatible(v['features'],gap['features']) for v in resolved.values()):
                state.diag('IMPLICIT_CHAIN_FEATURE_CONFLICT',gap['gap_id']); continue
            value['decision_ref']=gap['gap_id']
            value['features']=gap['features']
            decision=state.decisions[gap['gap_id']]
            decision.outcome='RESOLVED'
            decision.history.append({'kind':'SEMANTIC_VALIDATION','validator':'implicit_binding','candidate_id':chosen})
            resolved[gap['gap_id']]=value


def add_memory_options(gap, rows, release):
    by_id={o['candidate_id']:o for o in gap['options']}
    for row in rows:
        if row.get('reference_kind')=='EVENT': continue
        features=row.get('features',())
        if features and not any(compatible(gap['features'],v) for v in features): continue
        cid='memory:'+row['entity_ref']
        old=by_id.get(cid,{})
        paths={tuple(path) for path in old.get('grounding_paths',())}
        paths.add(tuple(sorted(row['premise_support_refs'])))
        anchor=old.get('anchor_binding_ref',row['binding_ref']) if old.get('grounding_paths') and min(tuple(p) for p in old['grounding_paths'])<=tuple(sorted(row['premise_support_refs'])) else row['binding_ref']
        description=row['label']
        if row.get('memory_anchor_range'):description+='; source occurrence at '+str(row['memory_anchor_range'])
        if row.get('source_context'):description+='; original source: '+row['source_context']
        descriptions=list(dict.fromkeys([*old.get('source_descriptions',()),description]))
        by_id[cid]={'candidate_id':cid,'kind':'MEMORY','entity_ref':row['entity_ref'],
            'label':'Memory participant '+' | Another description of this same participant: '.join(descriptions),
            'source_descriptions':descriptions,'anchor_binding_ref':anchor,'context_decision_ref':gap['gap_id'],
            'grounding_paths':[list(path) for path in sorted(paths)]}
    gap['options']=list(by_id.values())
    from .narrative_groups import add_memory
    add_memory(gap,rows,release)
    if len(gap['options'])>policy(release)['max_candidates']: gap['search_incomplete']=True
