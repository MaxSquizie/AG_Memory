from collections.abc import Hashable, Iterable, Mapping
from typing import Protocol

type Variable = Hashable
type Value = Hashable
type Domains = Mapping[Variable, tuple[Value, ...]]
type Row = tuple[Value, ...]


class Factor(Protocol):
    @property
    def scope(self) -> tuple[Variable, ...]: ...

    def supports(self, domains: Domains) -> bool: ...


def factor_key(factor: Factor) -> tuple | None:
    key = getattr(factor, "immutable_key", None)
    if key is not None:
        return type(factor), factor.scope, key
    return None


class TableFactor:
    def __init__(self, scope: Iterable[Variable], rows: Iterable[Iterable[Value]]):
        self._scope = tuple(scope)
        self._rows = frozenset(tuple(row) for row in rows)
        if any(len(row) != len(self._scope) for row in self._rows):
            raise ValueError("Factor row length must match its scope")

    @property
    def scope(self) -> tuple[Variable, ...]:
        return self._scope

    @property
    def immutable_key(self) -> frozenset[Row] | None:
        if type(self) is TableFactor:
            return self._rows
        return None

    def supports(self, domains: Domains) -> bool:
        choices = tuple(domains[variable] for variable in self.scope)
        if all(len(values) == 1 for values in choices):
            return tuple(values[0] for values in choices) in self._rows
        return any(all(value in values for value, values in zip(row, choices)) for row in self._rows)
