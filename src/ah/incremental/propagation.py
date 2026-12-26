from collections import defaultdict, deque
from collections.abc import Iterable

from .costs import charge
from .constraints import Factor, Value, Variable


def propagate(
    domains: dict[Variable, tuple[Value, ...]], factors: tuple[Factor, ...],
    *, seeds: Iterable[int] | None = None,
) -> tuple[bool, int]:
    incident = defaultdict(list)
    for index, factor in enumerate(factors):
        for variable in factor.scope:
            incident[variable].append(index)

    pending = deque(range(len(factors)) if seeds is None else seeds)
    queued = set(pending)
    checks = 0

    while pending:
        index = pending.popleft()
        queued.remove(index)
        factor = factors[index]
        local = {variable: domains[variable] for variable in factor.scope}
        entailed = getattr(factor, "entailed", None)
        if entailed and entailed(local):
            charge("solver")
            checks += 1
            continue
        if all(len(values) == 1 for values in local.values()):
            charge("solver")
            checks += 1
            if not factor.supports(local):
                return False, checks
            continue

        for variable in factor.scope:
            values = local[variable]
            if len(values) == 1:
                continue
            kept = []
            for value in values:
                local[variable] = (value,)
                charge("solver")
                checks += 1
                if factor.supports(local):
                    kept.append(value)
            if not kept:
                return False, checks

            local[variable] = tuple(kept)
            if len(kept) != len(values):
                domains[variable] = local[variable]
                for neighbor in incident[variable]:
                    if neighbor != index and neighbor not in queued:
                        pending.append(neighbor)
                        queued.add(neighbor)

    return True, checks
