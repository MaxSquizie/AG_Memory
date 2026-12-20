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
from types import MappingProxyType
from typing import Iterable


class WriteRole(str, Enum):
    """The three write-capable mechanisms of the formalizer."""

    FORMALIZATION = "FORMALIZATION"
    INFERENCE = "INFERENCE"
    REVISION = "REVISION"


class WritePermissionError(ValueError):
    """A writer role attempted an operation it is not allowed to perform."""


_F = WriteRole.FORMALIZATION
_I = WriteRole.INFERENCE
_R = WriteRole.REVISION

WRITE_PERMISSIONS = MappingProxyType(
    {
        "DECLARE_FRAGMENT": frozenset({_F}),
        "ADD_ROOT_SUPPORT": frozenset({_F}),
        "SET_IDENTITY_BINDING": frozenset({_F}),
        "WRITE_COMMITTED_RX": frozenset({_F}),
        "LINK_OPEN_TEMPLATE": frozenset({_F}),
        "ENSURE_ENTITY": frozenset({_F}),
        "ENSURE_TEMPLATE": frozenset({_F}),
        "ENSURE_GROUP": frozenset({_F}),
        "ENSURE_LINK": frozenset({_F}),
        "ENSURE_LEXICAL_FORMS": frozenset({_F}),
        "SUPERSEDE_VERSION": frozenset({_F}),
        "ADD_SYMBOL": frozenset({_F}),
        "ADD_TEMPLATE": frozenset({_F}),
        "ADD_HYPERNODE": frozenset({_F}),
        "ADD_LINK": frozenset({_F}),
        "ADD_GROUP": frozenset({_F}),
        "ADD_SCOPE": frozenset({_F}),
        "ADD_TIME_ASSERTION": frozenset({_F, _I}),
        "ADD_DERIVED_SUPPORT": frozenset({_F, _I}),
        "ENSURE_NODE": frozenset({_F, _I}),
        "ENSURE_FUNCTION": frozenset({_F, _I}),
        "MATERIALIZE_USAGE_LINK": frozenset({_F, _I}),
        "RETRACT": frozenset({_R}),
        "RETRACT_OBSERVATION": frozenset({_R}),
        "SUPERSEDE_OBSERVATION": frozenset({_R}),
        "RETRACT_USAGE_LINK": frozenset({_R}),
    }
)

RETRACTION_METHODS: frozenset[str] = frozenset(
    {
        "retract",
        "retract_observation",
        "supersede_observation",
        "retract_usage_link",
    }
)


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
        raise WritePermissionError(f"WRITE_PERMISSION_DENIED:{writer.value}:{op_type}")


def authorize_plan(writer: WriteRole, ops: Iterable) -> None:
    """Authorize every op in a commit plan against ``writer`` (fail-closed)."""
    for op in ops:
        authorize_write(writer, op.op_type)


_FORMALIZATION = object()
_REVISION = object()


def require_writer(grant, role):
    expected = {_F: _FORMALIZATION, _R: _REVISION}.get(role)
    if expected is None or grant is not expected:
        raise WritePermissionError(f"WRITE_PERMISSION_REQUIRED:{role.value}")
