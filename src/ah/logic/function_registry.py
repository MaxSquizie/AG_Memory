from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from ah.model import BoundVar, Operand, Ref, RefKind, VariableSort, TimeLiteral, CountLiteral


OperandValidator = Callable[[tuple[Operand, ...]], None]
Renderer = Callable[[tuple[str, ...]], str]


def _refs_only(operands: tuple[Operand, ...]) -> None:
    if any(not isinstance(item, Ref) for item in operands):
        raise ValueError("Function expects canonical AH references as operands")


def _proposition_refs(operands: tuple[Operand, ...]) -> None:
    _refs_only(operands)
    # A K operand is reserved for a canonical AMBIGUOUS_PROPOSITION group.  The
    # registry cannot inspect graph metadata, so Integration owns that stronger
    # validation and clarification rewires the K to its selected N/G before the
    # formula is evaluated.
    invalid = [
        item
        for item in operands
        if isinstance(item, Ref)
        and item.kind not in {RefKind.N, RefKind.G, RefKind.K}
    ]
    if invalid:
        kinds = ", ".join(item.kind.value for item in invalid)
        raise ValueError(
            f"Function expects proposition refs (N/G or pending proposition K), got: {kinds}"
        )


def _quantifier(operands: tuple[Operand, ...]) -> None:
    # v0.12.98 progress builds could persist a declaration-only quantifier as
    # ``(BoundVar,)`` while the body representation was still being designed.
    # Keep that shape loadable, but only the two-operand form is executable.
    if len(operands) not in {1, 2}:
        raise ValueError("Quantifier expects BoundVar or (BoundVar, body_ref)")
    variable = operands[0]
    if not isinstance(variable, BoundVar):
        raise ValueError("Quantifier first operand must be BoundVar")
    if len(operands) == 1:
        return
    body = operands[1]
    if not isinstance(body, Ref) or body.kind not in {
        RefKind.N,
        RefKind.G,
        RefKind.K,
    }:
        raise ValueError(
            "Quantifier body must reference a proposition/formula "
            "(N/G or pending proposition K)"
        )


def _relevant_past(operands: tuple[Operand, ...]) -> None:
    variable, anchor = operands
    if not isinstance(variable, BoundVar) or variable.sort is not VariableSort.TIME:
        raise ValueError("RELEVANT_PAST first operand must be a TIME BoundVar")
    if not isinstance(anchor, Ref) or anchor.kind is not RefKind.M:
        raise ValueError("RELEVANT_PAST anchor must reference semantic time M")


def _temporal_anchors(operands: tuple[Operand, ...]) -> None:
    if all(isinstance(x,TimeLiteral) or isinstance(x,Ref) and x.kind in {RefKind.N,RefKind.G} for x in operands):
        return
    if all(isinstance(x,TimeLiteral) for x in operands):
        return
    # Old snapshots may use semantic time entities. Native V7 writes literals.
    if all(isinstance(x,Ref) and x.kind is RefKind.M for x in operands):
        return
    raise ValueError('Temporal operator requires time anchors or proposition references')


def _numeric_quantifier(operands):
    if (not isinstance(operands[0], BoundVar) or operands[0].sort not in {VariableSort.ENTITY,VariableSort.UNKNOWN}
            or not isinstance(operands[1], Ref) or operands[1].kind not in {RefKind.N,RefKind.G}
            or not isinstance(operands[2], CountLiteral)):
        raise ValueError('Numeric scope requires [entity_bound_var, body_ref, count_literal]')


def _render_quantifier(name: str, operands: tuple[str, ...]) -> str:
    # A one-operand form is legacy-loadable only. Rendering it must nevertheless
    # stay total so old snapshots can be inspected without crashing diagnostics.
    if len(operands) == 1:
        return f"{name} {operands[0]}: <UNRESOLVED_BODY>"
    return f"{name} {operands[0]}: ({operands[1]})"


@dataclass(frozen=True, slots=True)
class FunctionSpec:
    """Deterministic code contract for one canonical ``g.ID``.

    Registries are machine semantics, not AH memory.  ``aliases`` exist only for
    backward compatibility with already persisted canonical data (notably ``IF``
    from the pre-v4 implementation).  New code should use ``function_id``.
    """

    function_id: str
    min_operands: int
    max_operands: int | None
    renderer: Renderer
    reasoner_handler: str | None = None
    aliases: tuple[str, ...] = ()
    operand_validator: OperandValidator | None = None

    def validate_arity(self, count: int) -> None:
        if count < self.min_operands:
            raise ValueError(f"{self.function_id} expects at least {self.min_operands} operand(s)")
        if self.max_operands is not None and count > self.max_operands:
            raise ValueError(f"{self.function_id} expects at most {self.max_operands} operand(s)")

    def validate_operands(self, operands: tuple[Operand, ...]) -> None:
        self.validate_arity(len(operands))
        if self.operand_validator is not None:
            self.operand_validator(operands)


class FunctionRegistry:
    """Explicit conservative registry for functional/logical ``g`` semantics.

    Unknown function ids are rejected.  This is the code-level counterpart of the
    v4 invariant that a new ``g.ID`` is legal only together with deterministic
    machine semantics; the registry is not a knowledge store and does not carry
    activation or truth values.
    """

    def __init__(self) -> None:
        self._specs: dict[str, FunctionSpec] = {}
        self._aliases: dict[str, str] = {}
        self._register_builtins()

    @staticmethod
    def _key(value: str) -> str:
        key = value.strip().upper()
        if not key:
            raise ValueError("function_id must be non-empty")
        return key

    def _register_builtins(self) -> None:
        for numeric in ('AT_LEAST_N','EXACTLY_N','AT_MOST_N'):
            self.register(FunctionSpec(numeric,3,3,
                lambda xs,name=numeric: f'{name}({xs[0]}, {xs[1]}, {xs[2]})',
                reasoner_handler=numeric,operand_validator=_numeric_quantifier))
        # AND/OR are also used by the existing canonical representation of
        # coordinated entity-valued actants.  Therefore their core validator only
        # requires Ref operands; the reasoner applies propositional semantics only
        # when those refs denote N/G expressions.
        self.register(
            FunctionSpec(
                "AND", 2, None,
                lambda xs: " AND ".join(f"({x})" for x in xs),
                reasoner_handler="AND",
                operand_validator=_refs_only,
            )
        )
        self.register(
            FunctionSpec(
                "OR", 2, None,
                lambda xs: " OR ".join(f"({x})" for x in xs),
                reasoner_handler="OR",
                operand_validator=_refs_only,
            )
        )
        # Propositional n-ary XOR means exactly one true alternative.  It is
        # deliberately not parity XOR, matching natural-language exclusive choice.
        self.register(
            FunctionSpec(
                "XOR", 2, None,
                lambda xs: " XOR ".join(f"({x})" for x in xs),
                reasoner_handler="XOR",
                operand_validator=_proposition_refs,
            )
        )
        self.register(
            FunctionSpec(
                "NOT", 1, 1,
                lambda xs: f"NOT ({xs[0]})",
                reasoner_handler="NOT",
                operand_validator=_proposition_refs,
            )
        )
        # Modal wrappers have deliberately shallow semantics. Their presence can
        # itself be proved, but no wrapper licenses its operand as ordinary truth.
        for modal_id in ("POSSIBLE", "REQUIRED", "PERMITTED"):
            self.register(
                FunctionSpec(
                    modal_id, 1, 1,
                    lambda xs, name=modal_id: f"{name} ({xs[0]})",
                    reasoner_handler=modal_id,
                    operand_validator=_proposition_refs,
                )
            )
        self.register(
            FunctionSpec(
                "FALSE", 1, 1,
                lambda xs: f"FALSE ({xs[0]})",
                reasoner_handler="FALSE",
                operand_validator=_proposition_refs,
            )
        )
        self.register(
            FunctionSpec(
                "CONTRADICTS", 2, 2,
                lambda xs: f"CONTRADICTS ({xs[0]}, {xs[1]})",
                reasoner_handler="CONTRADICTS",
                operand_validator=_proposition_refs,
            )
        )
        self.register(
            FunctionSpec(
                "CORRECTS", 2, 2,
                lambda xs: f"CORRECTS ({xs[0]} -> {xs[1]})",
                reasoner_handler="CORRECTS",
                operand_validator=_proposition_refs,
            )
        )
        self.register(
            FunctionSpec(
                "IMPLIES", 2, 2,
                lambda xs: f"IF ({xs[0]}) THEN ({xs[1]})",
                reasoner_handler="IMPLIES",
                aliases=("IF",),
                operand_validator=_proposition_refs,
            )
        )
        self.register(
            FunctionSpec(
                "FORALL", 1, 2,
                lambda xs: _render_quantifier("FORALL", xs),
                reasoner_handler="FORALL",
                operand_validator=_quantifier,
            )
        )
        self.register(
            FunctionSpec(
                "EXISTS", 1, 2,
                lambda xs: _render_quantifier("EXISTS", xs),
                reasoner_handler="EXISTS",
                operand_validator=_quantifier,
            )
        )
        self.register(
            FunctionSpec(
                "RELEVANT_PAST", 2, 2,
                lambda xs: f"RELEVANT_PAST ({xs[0]}, {xs[1]})",
                reasoner_handler="RELEVANT_PAST",
                operand_validator=_relevant_past,
            )
        )
        for temporal_id in ("START", "STOP", "CONTINUE", "AGAIN", "NO_LONGER"):
            self.register(
                FunctionSpec(
                    temporal_id, 1, 1,
                    lambda xs, name=temporal_id: f"{name} ({xs[0]})",
                    reasoner_handler=temporal_id,
                    operand_validator=_proposition_refs,
                )
            )

        for fid,arity in (("NECESSARY",1),("COUNTERFACTUAL",2),("BEFORE",2),("AFTER",2),("DURING",2),("ASSOCIATION",2)):
            self.register(FunctionSpec(fid,arity,arity,lambda xs,name=fid: name+"("+", ".join(xs)+")",reasoner_handler=fid if fid in {'BEFORE','AFTER','DURING'} else None,operand_validator=_temporal_anchors if fid in {'BEFORE','AFTER','DURING'} else _proposition_refs))

    def register(self, spec: FunctionSpec) -> None:
        canonical = self._key(spec.function_id)
        if canonical in self._specs or canonical in self._aliases:
            raise ValueError(f"Function already registered: {canonical}")
        aliases = tuple(self._key(item) for item in spec.aliases)
        if len(set(aliases)) != len(aliases):
            raise ValueError(f"Duplicate alias in FunctionSpec {canonical}")
        for alias in aliases:
            if alias in self._specs or alias in self._aliases or alias == canonical:
                raise ValueError(f"Function alias already registered: {alias}")
        normalized = FunctionSpec(
            canonical,
            spec.min_operands,
            spec.max_operands,
            spec.renderer,
            reasoner_handler=(spec.reasoner_handler.upper() if spec.reasoner_handler else None),
            aliases=aliases,
            operand_validator=spec.operand_validator,
        )
        self._specs[canonical] = normalized
        for alias in aliases:
            self._aliases[alias] = canonical

    def canonical_id(self, function_id: str) -> str:
        key = self._key(function_id)
        if key in self._specs:
            return key
        try:
            return self._aliases[key]
        except KeyError as exc:
            raise KeyError(f"No deterministic FunctionRegistry handler for {function_id!r}") from exc

    def get(self, function_id: str) -> FunctionSpec:
        return self._specs[self.canonical_id(function_id)]

    def canonical_key(self, function_id, operands):
        from ah.model.operands import function_key
        canonical = self.canonical_id(function_id)
        self.validate(canonical, operands)
        if canonical in {"FORALL", "EXISTS"} and len(operands) != 2:
            raise ValueError("QUANTIFIER_ARITY_INVALID")
        if canonical == "XOR" and len(operands) != 2:
            raise ValueError("XOR_ARITY_INVALID")
        if canonical in {"AND", "OR"} and any(x.kind in {RefKind.S, RefKind.T, RefKind.L} for x in operands):
            raise ValueError("Expected proposition or participant operands")
        return function_key(canonical, operands)

    def validate(self, function_id: str, operands: tuple[Operand, ...]) -> FunctionSpec:
        spec = self.get(function_id)
        spec.validate_operands(operands)
        return spec

    def render(self, function_id: str, operands: tuple[str, ...]) -> str:
        spec = self.get(function_id)
        spec.validate_arity(len(operands))
        return spec.renderer(operands)

    def reasoner_handler(self, function_id: str) -> str | None:
        return self.get(function_id).reasoner_handler

    def items(self) -> tuple[FunctionSpec, ...]:
        return tuple(self._specs[key] for key in sorted(self._specs))
