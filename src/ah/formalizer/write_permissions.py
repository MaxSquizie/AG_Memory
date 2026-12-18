# -*- coding: utf-8 -*-
"""Write-permission model (P02.8) — separation of write rights between mechanisms.

V8 «Разграничение прав записи»: three mechanisms receive distinct write
capabilities; every other mechanism is read-only.

* ``FORMALIZATION`` — records *received information* (facts): graph nodes,
  usage links, ROOT supports, temporal assertions, identity bindings,
  fragments, committed-RX cache, migration links.
* ``INFERENCE`` — records *proven consequences*: DERIVED supports, plus the
  conclusion nodes / temporal assertions / operator usage links a derivation
  needs in order to state its consequence.
* ``REVISION`` — *changes the relevance* of knowledge: supersession of a
  version and the retraction family (assertion / binding / support /
  observation / usage-link retraction).

The store boundary enforces the model: a plan may only carry operations its
writer role is allowed to emit, and a retraction may only be performed by the
revision role. Read paths are untouched — every mechanism keeps full read
access (V8 «Права чтения»).

The matrix is deliberately explicit: an operation that is not listed here is
not writable by anyone (fail-closed), so a new mutation type cannot silently
become world-writable.
"""
from __future__ import annotations

from enum import Enum
from typing import Iterable


class WriteRole(str, Enum):
    """The three write-capable mechanisms of the formalizer."""

    FORMALIZATION = "FORMALIZATION"  # T6: received information (facts)
    INFERENCE = "INFERENCE"          # goal executor: proven consequences
    REVISION = "REVISION"            # T6b / retraction: relevance changes


class WritePermissionError(ValueError):
    """A writer role attempted an operation it is not allowed to perform."""


# --------------------------------------------------------------------------- #
# Operation type -> writer roles allowed to emit it. Fail-closed: an op_type
# absent from this map is not writable by any role.
# --------------------------------------------------------------------------- #
_F = WriteRole.FORMALIZATION
_I = WriteRole.INFERENCE
_R = WriteRole.REVISION

WRITE_PERMISSIONS: dict[str, frozenset[WriteRole]] = {
    # -- formalization: received information (facts) ------------------------ #
    "DECLARE_FRAGMENT":        frozenset({_F}),
    "ADD_ROOT_SUPPORT":        frozenset({_F}),
    "SET_IDENTITY_BINDING":    frozenset({_F}),
    "WRITE_COMMITTED_RX":      frozenset({_F}),
    "LINK_OPEN_TEMPLATE":      frozenset({_F}),
    "ENSURE_ENTITY":           frozenset({_F}),
    "ENSURE_TEMPLATE":         frozenset({_F}),
    "ENSURE_GROUP":            frozenset({_F}),
    "ENSURE_LINK":             frozenset({_F}),
    "ENSURE_LEXICAL_FORMS":    frozenset({_F}),
    # Retiring the superseded version is part of committing the new one, so it
    # rides the formalization plan (native_plan.py), not a revision action.
    "SUPERSEDE_VERSION":       frozenset({_F}),
    # Graph op-types emitted by the formalization path (ir_to_graph.py). They
    # are listed so the matrix covers every known formalization op-type; note
    # that _apply currently rejects them as LEGACY_MUTATION_NOT_ALLOWED, so
    # they are not yet writable through commit_transaction in practice.
    "ADD_SYMBOL":              frozenset({_F}),
    "ADD_TEMPLATE":            frozenset({_F}),
    "ADD_HYPERNODE":           frozenset({_F}),
    "ADD_LINK":                frozenset({_F}),
    "ADD_GROUP":               frozenset({_F}),
    "ADD_SCOPE":               frozenset({_F}),
    # -- shared: a derivation states its consequence with these too --------- #
    # T6 also emits these while recording received information (e.g. the
    # AND_ELIMINATION conjuncts of a conjunction), so they are not inference-
    # exclusive; what inference may NOT do is add ROOT grounds or fragments.
    "ADD_TIME_ASSERTION":      frozenset({_F, _I}),
    "ADD_DERIVED_SUPPORT":     frozenset({_F, _I}),
    "ENSURE_NODE":             frozenset({_F, _I}),
    "ENSURE_FUNCTION":         frozenset({_F, _I}),
    "MATERIALIZE_USAGE_LINK":  frozenset({_F, _I}),
    # -- revision: relevance changes ---------------------------------------- #
    # Retraction-family store methods (not StoreOp types; enforced by the
    # revision-role write methods themselves). Fail-closed: only REVISION.
    "RETRACT":                 frozenset({_R}),
    "RETRACT_OBSERVATION":     frozenset({_R}),
    "SUPERSEDE_OBSERVATION":   frozenset({_R}),
    "RETRACT_USAGE_LINK":      frozenset({_R}),
}

# Retraction-family store methods, all owned by the revision role.
RETRACTION_METHODS: frozenset[str] = frozenset({
    "retract",
    "retract_observation",
    "supersede_observation",
    "retract_usage_link",
})


def allowed_roles(op_type: str) -> frozenset[WriteRole]:
    """Writer roles permitted to emit ``op_type`` (empty if unknown)."""
    return WRITE_PERMISSIONS.get(op_type, frozenset())


def authorize_write(writer: WriteRole, op_type: str) -> None:
    """Raise :class:`WritePermissionError` unless ``writer`` may emit ``op_type``."""
    if not isinstance(writer, WriteRole):
        raise WritePermissionError(f"WRITE_PERMISSION_INVALID_ROLE:{writer!r}")
    allowed = WRITE_PERMISSIONS.get(op_type)
    if allowed is None:
        raise WritePermissionError(f"WRITE_PERMISSION_UNKNOWN_OP:{op_type}")
    if writer not in allowed:
        raise WritePermissionError(
            f"WRITE_PERMISSION_DENIED:{writer.value}:{op_type}")


def authorize_plan(writer: WriteRole, ops: Iterable) -> None:
    """Authorize every op in a commit plan against ``writer`` (fail-closed)."""
    for op in ops:
        authorize_write(writer, op.op_type)