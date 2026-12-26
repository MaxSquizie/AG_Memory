from .costs import charge
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from heapq import heapify, heappop, heappush
from itertools import combinations

from .constraints import Factor, Row, Value, Variable, factor_key
from .propagation import propagate


@dataclass(frozen=True, slots=True, eq=False)
class _Message:
    counts: dict[Row, int]


@dataclass(frozen=True, slots=True)
class _Bucket:
    variable: Variable
    separator: tuple[Variable, ...]
    rows: dict[Row, Row]
    message: _Message
    children: tuple[tuple[Variable, tuple[Variable, ...]], ...]


type BucketCache = dict[Variable, tuple[tuple, _Bucket]]


@dataclass(frozen=True, slots=True)
class _Decomposition:
    variables: tuple[Variable, ...]
    scopes: tuple[tuple[Variable, ...], ...]
    order: tuple[Variable, ...]
    width: int


@dataclass(slots=True)
class SolverMetrics:
    induced_width: int = 0
    support_checks: int = 0
    factor_checks: int = 0
    message_reads: int = 0
    table_rows_examined: int = 0
    table_rows_stored: int = 0
    separator_entries: int = 0
    components_solved: int = 0
    components_reused: int = 0
    buckets_built: int = 0
    buckets_reused: int = 0
    messages_unchanged: int = 0
    decomposition_variables: int = 0
    decompositions_reused: int = 0


@dataclass(frozen=True, slots=True)
class Solution:
    count: int
    metrics: SolverMetrics
    _fixed: dict[Variable, Value]
    _buckets: tuple[_Bucket, ...]
    _decomposition: _Decomposition | None = None

    @property
    def exists(self) -> bool:
        return self.count > 0

    def supports(self) -> dict[Variable, frozenset[Value]]:
        if not self.exists:
            return {}
        supported = {variable: {value} for variable, value in self._fixed.items()}
        reachable = defaultdict(set)
        for bucket in reversed(self._buckets):
            keys = reachable.pop(bucket.variable) if bucket.separator else ((),)
            values = supported.setdefault(bucket.variable, set())
            for key in keys:
                env = dict(zip(bucket.separator, key))
                for value in bucket.rows[key]:
                    values.add(value)
                    env[bucket.variable] = value
                    for child, separator in bucket.children:
                        reachable[child].add(tuple(env[variable] for variable in separator))
        return {variable: frozenset(values) for variable, values in supported.items()}

    def value_counts(self, variables):
        wanted = set(variables)
        if not self.exists:
            return {}
        counts = {k: {v: self.count} for k, v in self._fixed.items() if k in wanted}
        messages = {b.variable: b.message.counts for b in self._buckets}
        contexts = defaultdict(lambda: defaultdict(int))
        for bucket in reversed(self._buckets):
            variable = bucket.variable
            if bucket.separator:
                weights = contexts.pop(variable)
            else:
                weights = {(): self.count // messages[variable][()]}
            totals = defaultdict(int)
            for key, outside in weights.items():
                env = dict(zip(bucket.separator, key))
                for value in bucket.rows[key]:
                    charge("solver")
                    env[variable] = value
                    weight = outside
                    children = []
                    for child, separator in bucket.children:
                        address = tuple(env[k] for k in separator)
                        multiplicity = messages[child][address]
                        weight *= multiplicity
                        children.append((child, address, multiplicity))
                    totals[value] += weight
                    for child, address, multiplicity in children:
                        contexts[child][address] += weight // multiplicity
            if variable in wanted:
                counts[variable] = dict(totals)
        return counts

    def enumerate(self) -> Iterator[dict[Variable, Value]]:
        if not self.exists:
            return
        env = dict(self._fixed)
        if not self._buckets:
            yield env
            return
        buckets = self._buckets[::-1]
        stack = []
        depth = 0
        while depth >= 0:
            bucket = buckets[depth]
            if len(stack) == depth:
                key = tuple(env[variable] for variable in bucket.separator)
                stack.append(iter(bucket.rows[key]))
            try:
                env[bucket.variable] = next(stack[depth])
            except StopIteration:
                stack.pop()
                env.pop(bucket.variable, None)
                depth -= 1
                continue
            if depth == len(buckets) - 1:
                yield dict(env)
            else:
                depth += 1


def _elimination_order(graph: dict[Variable, set[Variable]], metrics: SolverMetrics) -> list[Variable]:
    rank = {variable: index for index, variable in enumerate(graph)}
    pending = [(len(neighbors), rank[variable], variable) for variable, neighbors in graph.items()]
    heapify(pending)
    order = []
    while graph:
        degree, _, variable = heappop(pending)
        if variable not in graph or degree != len(graph[variable]):
            continue
        neighbors = graph.pop(variable)
        metrics.induced_width = max(metrics.induced_width, degree)
        order.append(variable)
        for neighbor in neighbors:
            graph[neighbor].remove(variable)
            graph[neighbor].update(neighbors - {neighbor})
            heappush(pending, (len(graph[neighbor]), rank[neighbor], neighbor))
    return order


def _build_bucket(
    variable: Variable,
    separator: tuple[Variable, ...],
    factors: list[Factor],
    children: tuple[_Bucket, ...],
    domains: dict[Variable, tuple[Value, ...]],
    fixed: dict[Variable, Value],
    metrics: SolverMetrics,
) -> _Bucket:
    rows = defaultdict(list)
    counts = defaultdict(int)
    env = dict(fixed)
    order = (variable, *separator)
    position = {name: index for index, name in enumerate(order)}
    checks = [[] for _ in order]
    joins = [[] for _ in order]
    for factor in factors:
        checks[max(position.get(name, 0) for name in factor.scope)].append(factor)
    for child in children:
        joins[max(position[name] for name in child.separator)].append(child)
    lookups = []
    for depth, name in enumerate(order):
        indices = []
        for child in joins[depth]:
            prefix = tuple(k for k in child.separator if k != name)
            index = defaultdict(dict)
            column = child.separator.index(name)
            for key, count in child.message.counts.items():
                index[key[:column] + key[column + 1:]][key[column]] = count
            indices.append((prefix, index))
        lookups.append(indices)

    def options(depth):
        name = order[depth]
        matches = []
        for prefix, index in lookups[depth]:
            metrics.message_reads += 1
            match = index.get(tuple(env[k] for k in prefix))
            if not match:
                return
            matches.append(match)
        for value in domains[name]:
            weight = 1
            for match in matches:
                weight *= match.get(value, 0)
                if not weight:
                    break
            if weight:
                yield value, weight

    stack = [options(0)]
    weights = [1] * len(order)
    while stack:
        depth = len(stack) - 1
        name = order[depth]
        try:
            env[name], multiplier = next(stack[-1])
        except StopIteration:
            stack.pop()
            continue
        charge("solver")
        metrics.table_rows_examined += 1
        weight = weights[depth] * multiplier
        for factor in checks[depth]:
            metrics.factor_checks += 1
            if not factor.supports({k: (env[k],) for k in factor.scope}):
                break
        else:
            if depth < len(separator):
                weights[depth + 1] = weight
                stack.append(options(depth + 1))
            else:
                key = tuple(env[k] for k in separator)
                rows[key].append(env[variable])
                counts[key] += weight
                metrics.table_rows_stored += 1
    rows = {key: tuple(values) for key, values in rows.items()}
    counts = dict(counts)
    metrics.separator_entries += len(counts)
    addresses = tuple((child.variable, child.separator) for child in children)
    return _Bucket(variable, separator, rows, _Message(counts), addresses)


def _validated_inputs(domains: Mapping[Variable, Iterable[Value]], factors: Iterable[Factor]):
    current = {variable: tuple(dict.fromkeys(values)) for variable, values in domains.items()}
    factors = tuple(factors)
    for factor in factors:
        if len(set(factor.scope)) != len(factor.scope):
            raise ValueError("Factor scope repeats a variable")
        if not current.keys() >= set(factor.scope):
            raise ValueError("Factor scope references an unknown variable")
    return current, factors


def _bucket_signature(variable, separator, factors, children, domains, fixed):
    keys = tuple(factor_key(factor) for factor in factors)
    if None in keys:
        return None
    constants = tuple((name, fixed[name]) for factor in factors for name in factor.scope if name in fixed)
    return (
        separator,
        tuple(domains[name] for name in (variable, *separator)),
        keys,
        constants,
        tuple((child.variable, child.separator, child.message) for child in children),
    )


def solve(domains: Mapping[Variable, Iterable[Value]], factors: Iterable[Factor] = ()) -> Solution:
    current, factors = _validated_inputs(domains, factors)
    return _solve(current, factors)


def _solve(
    current: dict[Variable, tuple[Value, ...]], factors: tuple[Factor, ...],
    *, previous: BucketCache | None = None, updated: BucketCache | None = None,
    propagation_seeds: Iterable[int] | None = None,
    decomposition: _Decomposition | None = None,
) -> Solution:
    metrics = SolverMetrics()
    if any(not values for values in current.values()):
        return Solution(0, metrics, {}, ())
    satisfiable, metrics.support_checks = propagate(current, factors, seeds=propagation_seeds)
    if not satisfiable:
        return Solution(0, metrics, {}, ())

    fixed = {variable: values[0] for variable, values in current.items() if len(values) == 1}
    variables = tuple(variable for variable in current if variable not in fixed)
    active_factors = []
    for factor in factors:
        scope = tuple(variable for variable in factor.scope if variable not in fixed)
        entailed = getattr(factor, "entailed", None)
        if scope and not (entailed and entailed(current)):
            active_factors.append((factor, scope))

    scopes = tuple(scope for _, scope in active_factors) if updated is not None else ()
    if decomposition is not None and decomposition.variables == variables and decomposition.scopes == scopes:
        order = decomposition.order
        metrics.induced_width = decomposition.width
        metrics.decompositions_reused = 1
    else:
        graph = {variable: set() for variable in variables}
        for _, scope in active_factors:
            for left, right in combinations(scope, 2):
                graph[left].add(right)
                graph[right].add(left)
        order = tuple(_elimination_order(graph, metrics))
        metrics.decomposition_variables = len(order)
        decomposition = (
            _Decomposition(variables, scopes, order, metrics.induced_width)
            if updated is not None and variables else None
        )
    position = {variable: index for index, variable in enumerate(order)}
    assigned_factors = defaultdict(list)
    for factor, scope in active_factors:
        assigned_factors[min(scope, key=position.__getitem__)].append(factor)

    pending_messages = defaultdict(list)
    buckets = []
    count = 1
    for variable in order:
        assigned = assigned_factors[variable]
        children = tuple(pending_messages.pop(variable, ()))
        boundary = {other for factor in assigned for other in factor.scope if other not in fixed}
        boundary.update(other for child in children for other in child.separator)
        boundary.discard(variable)
        separator = tuple(sorted(boundary, key=position.__getitem__))
        bucket = None
        signature = None
        cached = None
        if previous is not None:
            signature = _bucket_signature(variable, separator, assigned, children, current, fixed)
            cached = previous.get(variable)
            if cached is not None and cached[0] == signature:
                bucket = cached[1]
                metrics.buckets_reused += 1
        if bucket is None:
            bucket = _build_bucket(variable, separator, assigned, children, current, fixed, metrics)
            metrics.buckets_built += 1
            if cached is not None:
                prior = cached[1]
                if prior.separator == separator and prior.message.counts == bucket.message.counts:
                    bucket = replace(bucket, message=prior.message)
                    metrics.messages_unchanged += 1
        if updated is not None and signature is not None:
            updated[variable] = signature, bucket
        if not bucket.message.counts:
            return Solution(0, metrics, {}, (), decomposition)
        buckets.append(bucket)
        if separator:
            pending_messages[separator[0]].append(bucket)
        else:
            count *= bucket.message.counts[()]

    return Solution(count, metrics, fixed, tuple(buckets), decomposition)
