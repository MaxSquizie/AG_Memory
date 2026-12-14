from collections import defaultdict
from collections.abc import Iterable, Mapping

from .constraints import Factor, Value, Variable, factor_key
from .separators import BucketCache, Solution, SolverMetrics, _solve, _validated_inputs


def _components(domains, factors):
    indices = {variable: index for index, variable in enumerate(domains)}
    parent = list(range(len(indices)))

    def root(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for factor in factors:
        if not factor.scope:
            continue
        first, *rest = factor.scope
        anchor = root(indices[first])
        for variable in rest:
            parent[root(indices[variable])] = anchor

    grouped_domains = defaultdict(dict)
    grouped_factors = defaultdict(list)
    for variable, values in domains.items():
        grouped_domains[root(indices[variable])][variable] = values
    for factor in factors:
        component = root(indices[factor.scope[0]]) if factor.scope else None
        grouped_factors[component].append(factor)
    if None in grouped_factors:
        yield {}, tuple(grouped_factors[None])
    for component, local_domains in grouped_domains.items():
        yield local_domains, tuple(grouped_factors[component])


class IncrementalSolver:
    def __init__(self) -> None:
        self._previous: dict[tuple[Variable, ...], tuple[tuple | None, Solution]] = {}
        self._messages: BucketCache = {}
        self._propagated: dict[Variable, tuple[Value, ...]] = {}
        self._checked_factors: set[tuple] = set()

    def solve(self, domains: Mapping[Variable, Iterable[Value]], factors: Iterable[Factor] = ()) -> Solution:
        current, factors = _validated_inputs(domains, factors)
        metrics = self.last_metrics = SolverMetrics()
        if any(not values for values in current.values()):
            return Solution(0, metrics, {}, ())

        updated = {}
        messages = {}
        propagated = {}
        checked_factors = set()
        fixed = {}
        buckets = []
        count = 1
        for local_domains, local_factors in _components(current, factors):
            keys = tuple(factor_key(factor) for factor in local_factors)
            signature = None if None in keys else (tuple(local_domains.items()), keys)
            component = tuple(local_domains)
            old_signature, old_result = self._previous.get(component, (None, None))
            if signature is None or old_signature != signature:
                seeds = [
                    index for index, (factor, key) in enumerate(zip(local_factors, keys))
                    if key is None or key not in self._checked_factors
                    or any(self._propagated.get(variable) != local_domains[variable] for variable in factor.scope)
                ]
                reduced = dict(local_domains)
                part = _solve(reduced, local_factors, previous=self._messages, updated=messages,
                              propagation_seeds=seeds,
                              decomposition=old_result._decomposition if old_result is not None else None)
                metrics.components_solved += 1
                metrics.support_checks += part.metrics.support_checks
                metrics.factor_checks += part.metrics.factor_checks
                metrics.message_reads += part.metrics.message_reads
                metrics.table_rows_examined += part.metrics.table_rows_examined
                metrics.table_rows_stored += part.metrics.table_rows_stored
                metrics.separator_entries += part.metrics.separator_entries
                metrics.buckets_built += part.metrics.buckets_built
                metrics.buckets_reused += part.metrics.buckets_reused
                metrics.messages_unchanged += part.metrics.messages_unchanged
                metrics.decomposition_variables += part.metrics.decomposition_variables
                metrics.decompositions_reused += part.metrics.decompositions_reused
            else:
                part = old_result
                metrics.components_reused += 1
                metrics.buckets_reused += len(part._buckets)
                for bucket in part._buckets:
                    cached = self._messages.get(bucket.variable)
                    if cached is not None:
                        messages[bucket.variable] = cached
                reduced = self._propagated
            if signature is not None or part._decomposition is not None:
                updated[component] = signature, part
            metrics.induced_width = max(metrics.induced_width, part.metrics.induced_width)
            if part.exists:
                propagated.update((variable, reduced[variable]) for variable in local_domains)
                checked_factors.update(key for key in keys if key is not None)
            if not part.exists:
                count = 0
            elif count:
                count *= part.count
                fixed.update(part._fixed)
                buckets.extend(part._buckets)

        self._previous = updated
        self._messages = messages
        self._propagated = propagated
        self._checked_factors = checked_factors
        if not count:
            return Solution(0, metrics, {}, ())
        return Solution(count, metrics, fixed, tuple(buckets))
