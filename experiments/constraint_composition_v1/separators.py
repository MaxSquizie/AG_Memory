from collections import defaultdict
from dataclasses import dataclass
from heapq import heapify, heappop, heappush
from itertools import combinations, product
from time import perf_counter
from csp_v4 import CSP, Limit
from boundary import Reading


@dataclass
class Bucket:
    variable: int
    separator: tuple
    rows: dict
    counts: dict
    children: tuple


class SeparatorSolver(CSP):
    def __init__(self, budget=1_000_000, seconds=10):
        super().__init__(budget, seconds)
        self.metrics = dict(unify_calls=0, support_checks=0, graph_steps=0,
                            table_rows_examined=0, factor_evals=0, message_reads=0,
                            table_rows_stored=0,
                            separator_entries=0, domain_values=0, factors=0,
                            buckets=0, width=0, max_domain=0)
        self.spent = 0

    def tick(self, name):
        self.metrics[name] += 1
        self.spent += 1
        if self.spent > self.budget or perf_counter() > self.deadline:
            raise Limit('operation budget')

    def order(self, graph):
        heap = [(len(adj), i) for i, adj in graph.items()]
        heapify(heap)
        result = []
        while graph:
            degree, i = heappop(heap)
            if i not in graph or degree != len(graph[i]):
                continue
            self.tick('graph_steps')
            neighbors = graph.pop(i)
            self.metrics['width'] = max(self.metrics['width'], degree)
            result.append(i)
            for a in neighbors:
                graph[a].remove(i)
            for a, b in combinations(neighbors, 2):
                self.tick('graph_steps')
                graph[a].add(b)
                graph[b].add(a)
            for a in neighbors:
                heappush(heap, (len(graph[a]), a))
        return result

    def solve(self, data, root_kind='V'):
        try:
            d, factors = self.compile(data, root_kind)
            if not d or any(not v for v in d.values()) or not self.propagate(d, factors):
                return Result('NO_SOLUTION', 0, {}, {}, (), {}, dict(self.metrics))
            fixed = {i: ds[0] for i, ds in d.items() if len(ds) == 1}
            active = {i: ds for i, ds in d.items() if len(ds) > 1}
            self.metrics['max_domain'] = max(map(len, d.values()))
            graph = {i: set() for i in active}
            scopes = []
            for f in factors:
                scope = tuple(i for i in f.scope if i in active and len({f.projection(i, v) for v in d[i]}) > 1)
                if scope:
                    scopes.append((f, scope))
                for a, b in combinations(scope, 2):
                    self.tick('graph_steps')
                    graph[a].add(b)
                    graph[b].add(a)
            order = self.order(graph)
            pos = {i: j for j, i in enumerate(order)}
            assigned = defaultdict(list)
            messages = defaultdict(list)
            for f, scope in scopes:
                assigned[min(scope, key=pos.__getitem__)].append((f, scope))
            buckets = {}
            count = 1
            for i in order:
                fs = assigned[i]
                children = tuple(messages[i])
                sep = tuple(sorted(set().union(*(set(s) for _, s in fs), *(set(buckets[c].separator) for c in children)) - {i}, key=pos.__getitem__))
                rows = defaultdict(list)
                counts = {}
                for key in product(*(active[j] for j in sep)):
                    env = dict(zip(sep, key))
                    weight = 1
                    for c in children:
                        if i in buckets[c].separator:
                            continue
                        self.tick('message_reads')
                        weight *= buckets[c].counts.get(tuple(env[j] for j in buckets[c].separator), 0)
                    for v in active[i]:
                        self.tick('table_rows_examined')
                        if not weight:
                            continue
                        env[i] = v
                        valid = True
                        for f, scope in fs:
                            self.tick('factor_evals')
                            local = {j: (env[j] if j in scope else d[j][0],) for j in f.scope}
                            if not f.supports(local):
                                valid = False
                                break
                        if not valid:
                            continue
                        w = weight
                        for c in children:
                            if i not in buckets[c].separator:
                                continue
                            self.tick('message_reads')
                            w *= buckets[c].counts.get(tuple(env[j] for j in buckets[c].separator), 0)
                            if not w:
                                break
                        if w:
                            rows[key].append((v, w))
                            counts[key] = counts.get(key, 0) + w
                            self.metrics['table_rows_stored'] += 1
                self.metrics['separator_entries'] += len(counts)
                self.metrics['buckets'] += 1
                buckets[i] = Bucket(i, sep, dict(rows), counts, children)
                if not counts:
                    return Result('NO_SOLUTION', 0, {}, {}, (), {}, dict(self.metrics))
                if sep:
                    messages[sep[0]].append(i)
                else:
                    count *= counts[()]
            return Result('COMPLETE', count, fixed, buckets, tuple(order), d, dict(self.metrics))
        except (Limit, MemoryError, RecursionError):
            return Result('UNRESOLVED', None, {}, {}, (), {}, dict(self.metrics))


@dataclass
class Result:
    status: str
    count: int | None
    fixed: dict
    buckets: dict
    order: tuple
    domains: dict
    metrics: dict

    @property
    def exists(self):
        return None if self.count is None else self.count > 0

    def supports(self, budget=1_000_000, seconds=10):
        if self.status == 'NO_SOLUTION':
            return {}, 0
        if self.status != 'COMPLETE':
            raise Limit('incomplete')
        deadline = perf_counter() + seconds
        work = len(self.fixed)
        if work > budget or perf_counter() > deadline:
            raise Limit('support budget')
        reachable = defaultdict(set)
        supported = {i: {v} for i, v in self.fixed.items()}
        for i in reversed(self.order):
            b = self.buckets[i]
            keys = reachable.pop(i, set()) if b.separator else {()}
            values = supported.setdefault(i, set())
            for key in keys:
                env = dict(zip(b.separator, key))
                for v, _ in b.rows[key]:
                    work += 1
                    if work > budget or perf_counter() > deadline:
                        raise Limit('support budget')
                    values.add(v)
                    env[i] = v
                    for c in b.children:
                        work += 1
                        if work > budget or perf_counter() > deadline:
                            raise Limit('support budget')
                        reachable[c].add(tuple(env[j] for j in self.buckets[c].separator))
        return {i: frozenset(v) for i, v in supported.items()}, work

    def enumerate(self, budget=1_000_000, seconds=10, stats=None):
        if stats is None:
            stats = {}
        stats.update(transitions=0, emitted_values=0, emitted_assignments=0)
        if self.status == 'NO_SOLUTION':
            return
        if self.status != 'COMPLETE':
            raise Limit('incomplete')
        order = self.order[::-1]
        env = dict(self.fixed)
        stack = []
        depth = 0
        work = 0
        deadline = perf_counter() + seconds
        while True:
            work += 1
            stats['transitions'] += 1
            if work > budget or perf_counter() > deadline:
                raise Limit('enumeration budget')
            if depth == len(order):
                work += len(env)
                if work > budget or perf_counter() > deadline:
                    raise Limit('enumeration budget')
                stats['emitted_values'] += len(env)
                stats['emitted_assignments'] += 1
                yield dict(env)
                if not depth:
                    return
                depth -= 1
            if len(stack) == depth:
                b = self.buckets[order[depth]]
                key = tuple(env[j] for j in b.separator)
                stack.append(iter(b.rows[key]))
            row = next(stack[depth], None)
            if row is None:
                stack.pop()
                env.pop(order[depth], None)
                if not depth:
                    return
                depth -= 1
            else:
                env[order[depth]] = row[0]
                depth += 1

    def readings(self, limit=100_000):
        if self.count is None or self.count > limit:
            raise Limit('extraction limit')
        return frozenset(Reading(tuple(sorted((i, v.features) for i, v in row.items())),
                                 frozenset((v.parent, v.relation, i) for i, v in row.items() if v.parent >= 0))
                         for row in self.enumerate())
