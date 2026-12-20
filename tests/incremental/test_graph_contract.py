from dataclasses import replace

import pytest

from ah.core import AHCore, JsonPersistence
from ah.config import PersistenceSettings
from ah.core.supports import SupportRecord
from ah.core.validation import ValidationError
from ah.formalizer.graph_ops import ensure_function, native_operand
from ah.formalizer.operator_algebra import FunctionRegistryV2
from ah.model import (
    ActantRole,
    BoundVar,
    CountLiteral,
    Domain,
    Ref,
    RefKind,
    TimeLiteral,
    VariableSort,
)


def statement(core, domain, participant):
    symbol = core.ensure_abstract_symbol("работать")
    template = core.add_template(domain, core.ref(symbol.uid), (ActantRole.SUBJECT,))
    meta = {"semantic_scope": "QUANTIFIED"} if isinstance(participant, BoundVar) else {}
    node, _ = core.add_hypernode(
        domain, core.ref(template.uid), {ActantRole.SUBJECT: participant}, 1, meta=meta
    )
    return core.ref(node.uid)


def test_domain_identity_and_typed_edges():
    core = AHCore()
    person = core.ref(core.add_entity(Domain.P).uid)
    rows = [statement(core, domain, person) for domain in Domain]
    assert [core.store.domain_of(r.uid) for r in rows] == list(Domain)
    templates = [core.store.get_hypernode(r.uid).template for r in rows]
    symbols = {core.store.get_template(t.uid).predicate for t in templates}
    assert len(symbols) == 1 and core.store.domain_of(next(iter(symbols)).uid) is None
    link = core.add_link("REPORT", rows[-1], rows[0], 0.5)
    assert core.ensure_link("REPORT", rows[0], rows[-1], 0.5)[1]
    with pytest.raises(KeyError):
        core.store.runtime_state(link.uid)
    before = core.store.all_uids()
    with pytest.raises(ValueError):
        core.add_function(Domain.C, "AND", tuple(templates))
    with pytest.raises(ValueError):
        core.add_function(Domain.C, "XOR", tuple(rows))
    with pytest.raises(ValueError):
        core.add_entity("C")
    with pytest.raises(ValueError):
        core.add_group(Domain.C, (Ref(person.uid, RefKind.N),))
    with pytest.raises(ValueError):
        core.add_link("REPORT", core.ref(link.uid), rows[0], 1)
    with pytest.raises(ValueError):
        core.add_hypernode(
            Domain.C, templates[0], {ActantRole.SUBJECT: templates[1]}, 1
        )
    with pytest.raises(ValueError):
        core.add_hypernode(Domain.C, templates[0], {ActantRole.OBJECT: person}, 1)
    with pytest.raises(ValueError):
        core.add_template(Domain.C, next(iter(symbols)), ("SUBJECT",))
    assert core.store.all_uids() == before


@pytest.mark.parametrize(
    "operator",
    ["AND", "OR", "XOR", "ASSOCIATION", "BEFORE", "AFTER", "DURING", "IMPLIES"],
)
def test_operator_identity_all_writers(operator):
    core = AHCore()
    left, right = [
        statement(core, Domain.C, core.ref(core.add_entity(Domain.P).uid))
        for _ in range(2)
    ]
    args = (left, right)
    expected = operator in {"AND", "OR", "XOR"}
    registry = FunctionRegistryV2()
    assert (
        registry.canonical_key(operator, args)
        == registry.canonical_key(operator, args[::-1])
    ) is expected
    first, new = core.ensure_function(Domain.C, operator, args)
    second, created = core.ensure_function(Domain.C, operator, args[::-1])
    assert new and created != expected and (first.uid == second.uid) == expected
    assert first.operands == args
    assert core.ensure_function(Domain.H, operator, args)[1]
    payload = dict(uid=first.uid, function_id=operator, operands=[right.uid, left.uid])
    if expected:
        assert ensure_function(core, payload) == first.uid
    else:
        with pytest.raises(ValueError, match="INTEGRITY_ERROR"):
            ensure_function(core, payload)


def test_typed_literals_and_invalid_operands():
    registry = FunctionRegistryV2()
    terms = [
        Ref("0", RefKind.N),
        Ref("0", RefKind.G),
        BoundVar(0),
        CountLiteral(0),
        TimeLiteral((0,)),
    ]
    assert len({registry.canonical_key("NOT", (x,)) for x in terms}) == len(terms)
    with pytest.raises(ValueError):
        BoundVar(True)
    with pytest.raises(ValueError):
        native_operand(AHCore(), {"bound_var": 0, "ref": "uid"})


def test_scoped_body_is_not_a_fact_or_standalone_premise(tmp_path):
    core = AHCore()
    x = BoundVar(0, VariableSort.ENTITY)
    body = statement(core, Domain.C, x)
    root = core.add_function(Domain.C, "EXISTS", (x, body))
    closed = core.ref(root.uid)
    assert core.add_support(closed, SupportRecord(()))
    wrong = core.add_function(
        Domain.C, "EXISTS", (BoundVar(0, VariableSort.TIME), body)
    )
    escape = core.add_function(Domain.C, "AND", (body, closed))
    group = core.add_group(Domain.C, (body,))
    for invalid in (
        body,
        core.ref(escape.uid),
        core.ref(wrong.uid),
        core.ref(group.uid),
    ):
        with pytest.raises(ValidationError, match="SCOPE_NOT_COVERED"):
            core.add_support(invalid, SupportRecord(()))
        assert not core.resolve_supports(invalid)
    with pytest.raises(ValidationError):
        core.add_support(closed, SupportRecord((body,)))
    with pytest.raises(ValidationError):
        core.edit_element(Domain.C, replace(root, operands=(BoundVar(1), body)))
    with pytest.raises(ValueError):
        core.add_function(Domain.C, "FORALL", (x,))
    codec = JsonPersistence(tmp_path / "memory", PersistenceSettings())
    raw = codec.export(core)
    assert codec.import_payload(raw).core.resolve_supports(closed)
    entry = next(v for v in raw["canonical"]["elements"] if v["uid"] == root.uid)
    entry["operands"][0]["local_id"] = 7
    with pytest.raises(ValueError, match="SCOPE_NOT_COVERED"):
        codec.import_payload(raw)


def test_old_quantifier_declaration_remains_readable_but_cannot_support_a_fact(tmp_path):
    core = AHCore()
    var = BoundVar(0, VariableSort.ENTITY)
    body = statement(core, Domain.C, var)
    root = core.add_function(Domain.C, "FORALL", (var, body))
    codec = JsonPersistence(tmp_path / "legacy", PersistenceSettings())
    payload = codec.export(core)
    entry = next(v for v in payload["canonical"]["elements"] if v["uid"] == root.uid)
    entry["operands"].pop()
    loaded = codec.import_payload(payload).core
    assert loaded.store.get_element_any_domain(root.uid).operands == (var,)
    with pytest.raises(ValidationError, match="SCOPE_NOT_COVERED"):
        loaded.add_support(loaded.ref(root.uid), SupportRecord(()))
