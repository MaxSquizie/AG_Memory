from __future__ import annotations

from ah.model import BoundVar, Hypernode, Ref, RefKind, Template


class ValidationError(ValueError):
    pass


def validate_ref_exists(store: "AHStoreLike", ref: Ref) -> None:
    if not isinstance(ref, Ref) or ref.kind is RefKind.L:
        raise ValidationError("Expected an element reference")
    if not store.has_uid(ref.uid):
        raise ValidationError(f"Dangling ref: {ref.kind.value}:{ref.uid}")
    actual = store.kind_of(ref.uid)
    if actual is not ref.kind:
        raise ValidationError(
            f"Ref kind mismatch for {ref.uid}: expected {ref.kind.value}, actual {actual.value}"
        )


def validate_hypernode(store: "AHStoreLike", node: Hypernode) -> Template:
    validate_ref_exists(store, node.template)
    template = store.get_template(node.template.uid)

    unexpected = set(node.actants) - set(template.roles)
    if unexpected:
        names = ", ".join(sorted(role.value for role in unexpected))
        raise ValidationError(
            f"Actants not allowed by template {template.uid}: {names}"
        )

    has_bound_vars = False
    for operand in node.actants.values():
        if isinstance(operand, Ref):
            if operand.kind is RefKind.T:
                raise ValidationError("A template cannot fill an actant role")
            validate_ref_exists(store, operand)
            continue
        if isinstance(operand, BoundVar):
            has_bound_vars = True
            continue
        raise ValidationError(f"Unsupported N actant operand: {type(operand).__name__}")

    if has_bound_vars:
        scope = str(node.meta.get("semantic_scope") or "").upper()
        if scope not in {"QUANTIFIED", "TEMPORAL_NEVER"}:
            raise ValidationError(
                "BoundVar actants are allowed only in QUANTIFIED formula-pattern "
                "N (including TEMPORAL_NEVER), not factual N"
            )

    return template


class AHStoreLike:
    def has_uid(self, uid: str) -> bool: ...
    def kind_of(self, uid: str) -> RefKind: ...
    def get_template(self, uid: str) -> Template: ...


def validate_closed_formula(store, root, replacement=None):
    from ah.model import FunctionSymbol, Group

    if not isinstance(root, Ref):
        raise ValidationError("Expected a typed formula root")
    stack = [(root, frozenset(), frozenset())]
    visited = set()
    while stack:
        term, bound, ancestors = stack.pop()
        if isinstance(term, BoundVar):
            if term not in bound:
                raise ValidationError(
                    "SCOPE_NOT_COVERED: free variable or sort mismatch"
                )
            continue
        if not isinstance(term, Ref):
            continue
        if term.kind is RefKind.L and not ancestors:
            link = store.get_link(term.uid)
            stack.extend((ref, bound, {term.uid}) for ref in (link.source, link.target))
            continue
        validate_ref_exists(store, term)
        if term.kind not in {RefKind.N, RefKind.G, RefKind.K}:
            continue
        if term.uid in ancestors:
            raise ValidationError("SCOPE_NOT_COVERED: cyclic formula")
        key = term.uid, bound
        if key in visited:
            continue
        visited.add(key)
        value = (
            replacement
            if replacement and replacement.uid == term.uid
            else store.get_element_any_domain(term.uid)
        )
        ancestors = ancestors | {term.uid}
        if isinstance(value, FunctionSymbol):
            children = value.operands
            if value.function_id.upper() in {
                "FORALL",
                "EXISTS",
                "AT_LEAST_N",
                "AT_MOST_N",
                "EXACTLY_N",
            }:
                if len(children) < 2 or not isinstance(children[0], BoundVar):
                    raise ValidationError("SCOPE_NOT_COVERED: missing binder or body")
                variable, body, *children = children
                if any(item.local_id == variable.local_id for item in bound):
                    raise ValidationError("SCOPE_NOT_COVERED: multiple active binders")
                stack.append((body, bound | {variable}, ancestors))
        elif isinstance(value, Group):
            children = value.members
        else:
            children = value.actants.values()
        stack.extend((child, bound, ancestors) for child in children)


def validate_supported_graph(core, replacement=None):
    for uid, records in core.supports.items():
        validate_closed_formula(core.store, core.ref(uid), replacement)
        for record in records:
            for premise in record.premise_refs:
                validate_closed_formula(core.store, premise, replacement)
    data = core.store._state.formalizer_state
    for record in data.get("supports", {}).values():
        if record.get("status") == "LIVE":
            validate_closed_formula(
                core.store, core.ref(record["conclusion_ref"]), replacement
            )
