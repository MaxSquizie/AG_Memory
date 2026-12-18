# -*- coding: utf-8 -*-
"""P2 — StoreOp -> live AHCore graph mutations (the op->graph half of the WP0.5 seam).

Counterpart to :mod:`ah.formalizer.ir_to_graph` (which emits ops purely): these handlers resolve each
op against a real ``AHCore`` transaction using find-or-create semantics, so a batch is IDEMPOTENT —
re-committing the same ops does not duplicate symbols/templates/hypernodes.

Handlers are pure functions of ``(core, payload)``: ``_apply_ops`` passes the COW-transaction core on
each call, so no handler holds cross-batch state. Actant/link endpoints default to lexical AbstractSymbol
resolution (S); an entity resolver can be swapped in later without touching the op contract.
"""

from __future__ import annotations

from typing import Any, Callable

from ah.core.supports import SupportRecord
from .canonical_ledger import KnowledgeIdentityError
from .support_som import FACT_GROUNDS, InvalidFactGround
from ah.formalizer.ir_to_graph import OPERATOR_TO_FUNCTION, ROLE_MAP
from ah.model import ActantRole, BoundVar, Domain, Property, Ref, VariableSort, TimeLiteral, CountLiteral


def _ensure_symbol(core: Any, form: str) -> Ref:
    existing = core.store.find_symbol_by_form(form)
    if existing is None:
        existing = core.add_abstract_symbol({form})
    return core.ref(existing.uid)


def _roles(payload_roles) -> tuple[ActantRole, ...]:
    from .resources.registry import RegistryReject
    try:
        return tuple(ActantRole(r) for r in payload_roles)
    except ValueError as exc:
        raise RegistryReject('REGISTRY_REJECT: unknown semantic role') from exc


def _get_or_create_template(core: Any, domain: Domain, pred_ref: Ref, roles: tuple[ActantRole, ...]) -> Ref:
    for t in core.store.find_templates_by_predicate(pred_ref.uid):
        if core.store.domain_of(t.uid) == domain and tuple(t.roles) == tuple(roles):
            return core.ref(t.uid)
    template = core.add_template(domain, pred_ref, roles)
    return core.ref(template.uid)


def _operand(core: Any, value: str | dict, domain: Domain = Domain.C) -> Ref:
    if isinstance(value, str):
        return _ensure_symbol(core, value)
    form = value.get("form")
    if not isinstance(form, str) or not form.strip():
        raise ValueError("LEXICAL_FORM_INVALID")
    if value["kind"] == "S":
        return _ensure_symbol(core, form)
    if value["kind"] != "M":
        raise ValueError("ENTITY_REF_TYPE_MISMATCH")
    if "uid" in value:
        uid = ensure_entity(core, {"uid": value["uid"], "name": form, "domain": domain.value})
    else:
        uid = core.add_entity(domain, {"name": Property("name", form, "str")}).uid
    return core.ref(uid)


# -- handlers -----------------------------------------------------------------

def handle_add_symbol(core: Any, p: dict) -> None:
    _ensure_symbol(core, p["form"])


def handle_add_template(core: Any, p: dict) -> None:
    domain = Domain(p["domain"])
    pred_ref = _ensure_symbol(core, p["predicate_form"])
    _get_or_create_template(core, domain, pred_ref, _roles(p.get("roles", ())))


def handle_add_hypernode(core: Any, p: dict) -> None:
    grounds = tuple(p.get("supports", ()))
    for ground in grounds:
        if ground not in FACT_GROUNDS:
            raise InvalidFactGround(ground)
    domain = Domain(p["domain"])
    pred_ref = _ensure_symbol(core, p["predicate_form"])
    roles = _roles(p.get("roles", ()))
    template_ref = _get_or_create_template(core, domain, pred_ref, roles)
    actants = {ActantRole(k): _operand(core, v, domain) for k, v in p.get("actants", {}).items()}
    node, _ = core.add_hypernode(domain, template_ref, actants, float(p.get("weight", 0.5)))
    for ground in grounds:
        core.add_support(core.ref(node.uid), SupportRecord((), relation_id=f"GROUND:{ground}"))


def handle_add_link(core: Any, p: dict) -> None:
    source = _operand(core, p["source"])
    target = _operand(core, p["target"])
    core.add_link(str(p["relation_id"]), source, target, float(p.get("weight", 0.5)))


def _value_token(core: Any, n) -> Ref:
    """Lightweight value token for a numeric bound (a number is a value, not a lexical symbol)."""
    return _ensure_symbol(core, f"n{float(n):g}")


def handle_add_group(core: Any, p: dict) -> None:
    """Materialize a K-group (e.g. a COREF_CLUSTER): resolve member forms to Refs, then group them."""
    domain = Domain(p["domain"])
    members = tuple(_operand(core, form, domain) for form in p.get("member_forms", ()))
    meta = {"kind": p["kind"]} if p.get("kind") else None
    core.add_group(domain, members, meta=meta)


def handle_add_scope(core: Any, p: dict) -> None:
    """Materialize a base frame then wrap it with an inner->outer operator chain (G-nodes).

    Quantifiers bind their target slot with a fresh BoundVar on a QUANTIFIED-scoped instance and
    register the var as an operand of EXISTS/FORALL. AT_LEAST_N adds a value token + one Link from
    the scope to its threshold (the brain-faithful "bounded concept": no separate cardinality node).
    Modal scopes (POSSIBLE/NECESSARY) are quarantined to Domain.H; ONLY attaches a uniqueness property
    to the restricted instance. Unregistered operators are skipped (reported upstream as uncovered).
    """
    domain = Domain(p["domain"])
    pred_ref = _ensure_symbol(core, p["base_predicate_form"])
    roles = _roles(p.get("base_roles", ()))
    template_ref = _get_or_create_template(core, domain, pred_ref, roles)
    base_actants = {ActantRole(k): _operand(core, v, domain) for k, v in p.get("base_actants", {}).items()}
    base_node, _ = core.add_hypernode(domain, template_ref, base_actants, 0.5)
    current = core.ref(base_node.uid)

    for step in p.get("chain", ()):
        op = step["op_type"]
        if op == "ONLY":
            core.add_property(base_node.uid, Property(name="only", value=True, type_name="bool"))
            continue
        fid = "EXISTS" if op == "AT_LEAST_N" else OPERATOR_TO_FUNCTION.get(op)
        if fid is None:
            raise ValueError("SCOPE_NOT_COVERED:"+op)
        node_domain = Domain.H if op in ("POSSIBLE", "NECESSARY") else domain
        if op in ("SOME", "EVERY", "AT_LEAST_N"):
            raw_vid = step.get("variable_id")
            try:
                vid: int | None = int(raw_vid) if raw_vid is not None else None
            except (TypeError, ValueError):
                vid = None
            var = BoundVar(vid or 0, VariableSort.ENTITY)
            q_actants = dict(base_actants)
            slot = step.get("target_slot")
            if slot and slot in ROLE_MAP:
                q_actants[ROLE_MAP[slot]] = var
            qnode, _ = core.add_hypernode(
                domain, template_ref, q_actants, 0.5, meta={"semantic_scope": "QUANTIFIED"}
            )
            gref = core.ref(core.add_function(node_domain, fid, (var, core.ref(qnode.uid))).uid)
            if op == "AT_LEAST_N" and step.get("bound_value") is not None:
                core.add_link("AT_LEAST", gref, _value_token(core, step["bound_value"]), 0.5)
            current = gref
        else:  # NOT / POSSIBLE / REQUIRED (unary); IF deferred to a two-operand slice
            if op == "IF":
                raise ValueError("IMPLIES_REQUIRES_TWO_OPERANDS")
            current = core.ref(core.add_function(node_domain, fid, (current,)).uid)


GRAPH_HANDLERS: dict[str, Callable[[Any, dict], Any]] = {
    "ADD_SYMBOL": handle_add_symbol,
    "ADD_TEMPLATE": handle_add_template,
    "ADD_HYPERNODE": handle_add_hypernode,
    "ADD_LINK": handle_add_link,
    "ADD_GROUP": handle_add_group,
    "ADD_SCOPE": handle_add_scope,
}


def register_graph_handlers(adapter: Any) -> None:
    """Register all graph op handlers on a Store adapter (idempotent)."""
    for op_type, handler in GRAPH_HANDLERS.items():
        adapter.register_op_handler(op_type, handler)

# Native operations carry typed references and preassigned stable IDs. They never
# resolve an ENTITY argument to an S token or fabricate a known TemplateMap entry.
def _check_domain(core, payload):
    uid = payload['uid']
    if 'domain' in payload and core.store.has_uid(uid) and core.store.domain_of(uid) != Domain(payload['domain']):
        raise KnowledgeIdentityError('IDENTITY_CONFLICT: different domain')


def ensure_entity(core,p):
    _check_domain(core, p)
    uid=p['uid']
    from .spatial_entities import validate_entity
    validate_entity(p)
    from .qualitative_group_entity import validate as validate_quantity
    validate_quantity(p)
    from .referential_placeholder import validate as validate_placeholder
    validate_placeholder(p)
    implicit=p.get('implicit_participant')
    if implicit is not None:
        base={'participant_kind','identity_status','source_scope'}
        group=implicit.get('participant_kind')=='GROUP' if isinstance(implicit,dict) else False
        entity=implicit.get('participant_kind')=='ENTITY' if isinstance(implicit,dict) else False
        extra={'membership_status','minimum_cardinality'} if group else ({'number_status','animacy_status'} if entity else set())
        if isinstance(implicit,dict) and 'narrative_scope_ref' in implicit:
            if implicit.get('participant_kind')!='INDIVIDUAL' or not isinstance(implicit['narrative_scope_ref'],str) or not implicit['narrative_scope_ref'].startswith('narrative-area:'):
                raise ValueError('IMPLICIT_PARTICIPANT_INVALID')
            extra=extra|{'narrative_scope_ref'}
        if (not isinstance(implicit,dict) or set(implicit)!=(base|extra)
                or implicit.get('participant_kind') not in {'INDIVIDUAL','GROUP','ENTITY'}
                or implicit.get('identity_status')!='UNIDENTIFIED'
                or not isinstance(implicit.get('source_scope'),str) or not implicit['source_scope']
                or group and (implicit['membership_status']!='UNKNOWN' or implicit['minimum_cardinality']!=2)
                or entity and (implicit['number_status']!='UNKNOWN' or implicit['animacy_status']!='UNKNOWN')
                or p.get('name')):
            raise ValueError('IMPLICIT_PARTICIPANT_INVALID')
    scalar={}
    for raw in p.get('scalar_properties',()):
        from decimal import Decimal,InvalidOperation
        if not isinstance(raw,dict) or set(raw)!={'name','value','type_name','unit'} or raw['type_name']!='decimal' or not isinstance(raw['value'],str) or len(raw['value'])>80 or any(not isinstance(raw[k],str) or not raw[k] for k in ('name','unit')):
            raise ValueError('SCALAR_VALUE_INVALID')
        try: value=Decimal(raw['value'])
        except InvalidOperation as exc: raise ValueError('SCALAR_VALUE_INVALID') from exc
        if not value.is_finite() or raw['name'] in scalar: raise ValueError('SCALAR_VALUE_INVALID')
        scalar[raw['name']]=Property(**raw)
    if p.get('reference_existing') and not core.store.has_uid(uid): raise ValueError('STALE_PLAN')
    if not core.store.has_uid(uid):
        props={}
        if p.get('name'): props['name']=Property('name',p['name'],'str')
        if 'name' in scalar: raise ValueError('SCALAR_VALUE_INVALID')
        props.update(scalar)
        core.add_entity(Domain(p.get('domain','C')),props,meta={'source_tag':p.get('source_tag'),'mention_ref':p.get('mention_ref'),
            **({'implicit_participant':implicit} if implicit is not None else {}),
            **({'qualitative_group':p['qualitative_group']} if p.get('qualitative_group') is not None else {}),
            **({'relative_place':p['relative_place']} if p.get('relative_place') is not None else {}),
            **({'referential_placeholder':p['referential_placeholder']} if p.get('referential_placeholder') is not None else {})},uid=uid)
    elif core.store.kind_of(uid).value!='M': raise KnowledgeIdentityError('ENTITY_REF_TYPE_MISMATCH')
    elif (p.get('name') and not p.get('reference_existing')
          and core.store.get_element_any_domain(uid).properties.get('name') != Property('name', p['name'], 'str')):
        raise KnowledgeIdentityError('IDENTITY_CONFLICT: different entity name')
    elif any(core.store.get_element_any_domain(uid).properties.get(k)!=v for k,v in scalar.items()):
        raise ValueError('SCALAR_VALUE_CONFLICT')
    elif implicit is not None and core.store.get_element_any_domain(uid).meta.get('implicit_participant')!=implicit:
        raise ValueError('IMPLICIT_PARTICIPANT_INVALID')
    elif p.get('referential_placeholder') is not None and core.store.get_element_any_domain(uid).meta.get('referential_placeholder')!=p['referential_placeholder']:
        raise ValueError('REFERENTIAL_PLACEHOLDER_INVALID')
    elif p.get('relative_place') is not None and core.store.get_element_any_domain(uid).meta.get('relative_place')!=p['relative_place']:
        raise ValueError('RELATIVE_PLACE_INVALID')
    elif p.get('qualitative_group') is not None and core.store.get_element_any_domain(uid).meta.get('qualitative_group')!=p['qualitative_group']:
        raise ValueError('QUALITATIVE_GROUP_INVALID')
    return uid


def ensure_lexical_forms(core,p):
    """Extend a selected paradigm; lexical S identity is not entity/sense identity."""
    surface=p['surface']
    lemma=p.get('lemma')
    if not isinstance(surface,str) or not surface.strip():
        raise ValueError('LEXICAL_FORM_INVALID')
    if lemma is not None and (not isinstance(lemma,str) or not lemma.strip()):
        raise ValueError('LEXICAL_FORM_INVALID')
    symbol=_ensure_symbol(core,lemma or surface)
    if surface not in core.store.get_symbol(symbol.uid).forms:
        core.add_symbol_form(symbol.uid,surface)
    return symbol.uid


def ensure_template(core,p):
    _check_domain(core, p)
    uid=p['uid']
    if core.store.has_uid(uid):
        if core.store.kind_of(uid).value != 'T':
            raise KnowledgeIdentityError('TEMPLATE_REF_TYPE_MISMATCH')
        existing = core.store.get_template(uid)
        if 'roles' in p and sorted(_roles(p['roles'])) != sorted(existing.roles):
            raise KnowledgeIdentityError('IDENTITY_CONFLICT: different template roles')
        predicate = p.get('predicate_lemma') or p.get('predicate_form')
        if predicate is not None and predicate not in core.store.get_symbol(existing.predicate.uid).forms:
            raise KnowledgeIdentityError('IDENTITY_CONFLICT: different template predicate')
        return uid
    if p.get('semantic_status')!='UNLINKED': raise ValueError('CANONICAL_MAPPING_MISSING')
    surface=p['predicate_form']
    lemma=p.get('predicate_lemma')
    # A selected lemma addresses the paradigm. A shared surface alone does not
    # merge an existing homograph with a newly established lexical identity.
    pred=core.ref(ensure_lexical_forms(core,{'surface':surface,'lemma':lemma}))
    core.add_template(Domain(p.get('domain','C')),pred,_roles(p['roles']),uid=uid)
    return uid


def native_operand(core,value):
    if isinstance(value,dict) and 'count_literal' in value:
        return CountLiteral(value['count_literal'])
    if isinstance(value,dict) and 'time_literal' in value:
        return TimeLiteral(tuple(value['time_literal']))
    if isinstance(value,dict) and 'bound_var' in value:
        return BoundVar(value['bound_var'],VariableSort(value.get('sort','ENTITY')))
    uid=value['ref'] if isinstance(value,dict) else value
    return core.ref(uid)


def ensure_node(core,p):
    _check_domain(core, p)
    uid=p['uid']
    from .resources.registry import OpenTemplateInvalid
    roles=_roles(p['actants'])
    template=core.store.get_template(p['template_ref'])
    if set(roles)-set(template.roles):
        raise OpenTemplateInvalid('OPEN_TEMPLATE_INVALID: actants not allowed by template')
    if core.store.has_uid(uid):
        if core.store.kind_of(uid).value!='N': raise KnowledgeIdentityError('NODE_REF_TYPE_MISMATCH')
        old=core.store.get_hypernode(uid)
        actants={ActantRole(k):native_operand(core,v) for k,v in p['actants'].items()}
        if old.template!=core.ref(p['template_ref']) or dict(old.actants)!=actants:
            raise KnowledgeIdentityError('INTEGRITY_ERROR: node content changed')
        return uid
    actants={ActantRole(k):native_operand(core,v) for k,v in p['actants'].items()}
    meta={'semantic_status':p.get('semantic_status','KNOWN'),'identity_key':p.get('identity_key'), 'temporal_mode':p.get('temporal_mode','UNKNOWN'),'source_tag':p.get('source_tag')}
    if p.get('action_description'):
        meta['action_description']=p['action_description']
    if any(isinstance(v, BoundVar) for v in actants.values()):
        meta['semantic_scope']='QUANTIFIED'
    core.add_hypernode(Domain(p.get('domain','C')),core.ref(p['template_ref']),actants,float(p.get('weight',0.5)),meta=meta,uid=uid,deduplicate=False,count_occurrence=False)
    return uid


def ensure_function(core,p):
    _check_domain(core, p)
    from .resources.registry import RegistryReject
    uid=p['uid']
    try:
        fid=core.function_registry.canonical_id(p['function_id'])
    except KeyError as exc:
        raise RegistryReject('REGISTRY_REJECT: unknown function '+str(p['function_id'])) from exc
    operands=tuple(native_operand(core,x) for x in p['operands'])
    core.function_registry.validate(fid,operands)
    if fid in {'BEFORE','AFTER','DURING'} and all(isinstance(x,TimeLiteral) for x in operands):
        from .temporal_order import compare_anchors
        if compare_anchors(fid,*operands) is False: raise ValueError('CONSTRAINT_CONFLICT')
    if fid in {'AND','OR','XOR'}:
        operands=tuple(sorted(operands,key=lambda x:(getattr(x,'kind',None).value if isinstance(x,Ref) else 'VAR',getattr(x,'uid',str(x)))))
    if fid in {'FORALL','EXISTS'} and len(operands)!=2: raise ValueError('QUANTIFIER_ARITY_INVALID')
    if core.store.has_uid(uid):
        old=core.store.get_element_any_domain(uid)
        if getattr(old, 'function_id', None) != fid or old.operands != operands:
            raise KnowledgeIdentityError('INTEGRITY_ERROR: function content changed')
    else: core.add_function(Domain(p.get('domain','C')),fid,operands,uid=uid)
    return uid


def ensure_group(core,p):
    _check_domain(core, p)
    uid = p['uid']
    members = tuple(sorted(p['members']))
    if not members or len(members) != len(set(members)):
        raise KnowledgeIdentityError('GROUP_MEMBERS_INVALID')
    if core.store.has_uid(uid):
        if core.store.kind_of(uid).value != 'K':
            raise KnowledgeIdentityError('GROUP_REF_TYPE_MISMATCH')
        group = core.store.get_element_any_domain(uid)
        if tuple(sorted(ref.uid for ref in group.members)) != members:
            raise KnowledgeIdentityError('IDENTITY_CONFLICT: different group members')
    else:
        core.add_group(Domain(p.get('domain', 'C')), tuple(core.ref(r) for r in members), uid=uid)
    return uid


def ensure_link(core,p):
    """Native L IDs must have an explicitly registered deterministic schema."""
    from ah.inference.schema import InferenceSchemaRegistry
    from .resources.registry import RegistryReject
    relation=p['link_type'].strip().upper()
    registry=getattr(core,'link_registry',None) or InferenceSchemaRegistry.default()
    if relation not in {spec.canonical_id for spec in registry.items()}:
        raise RegistryReject('REGISTRY_REJECT: unknown link '+relation)
    source,target=native_operand(core,p['source_ref']),native_operand(core,p['target_ref'])
    uid=p['uid']
    if core.store.has_uid(uid):
        old=core.store.get_link(uid)
        if old.relation_id!=relation or old.source!=source or old.target!=target:
            raise ValueError('INTEGRITY_ERROR: link content changed')
    else:
        core.add_link(relation,source,target,float(p.get('weight',0.5)),uid=uid)
    return uid


GRAPH_HANDLERS.update(ENSURE_ENTITY=ensure_entity,ENSURE_TEMPLATE=ensure_template,ENSURE_NODE=ensure_node,ENSURE_FUNCTION=ensure_function,ENSURE_GROUP=ensure_group,ENSURE_LINK=ensure_link,ENSURE_LEXICAL_FORMS=ensure_lexical_forms)
