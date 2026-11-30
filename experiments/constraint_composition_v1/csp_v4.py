from collections import defaultdict, deque
from dataclasses import dataclass
from itertools import product
from math import prod
from time import perf_counter
from boundary import Reading
from core import unify


class Limit(Exception):
    pass


@dataclass(frozen=True)
class Value:
    variant: int
    parent: int
    slot: tuple | None
    features: tuple
    relation: str = ''


@dataclass(frozen=True)
class Factor:
    kind: str
    scope: tuple
    key: tuple = ()
    required: bool = False

    def projection(self, i, v):
        if self.kind == 'cycle':
            return v.parent if v.parent in self.scope else -1
        if self.kind == 'root':
            return v.parent == -1
        return v.variant == self.key[1] if i == self.key[0] else v.slot == self.key

    def supports(self, domains, forced=None):
        def values(i):
            return (forced[1],) if forced is not None and i == forced[0] else domains[i]
        if self.kind == 'cycle':
            scope = set(self.scope)
            reverse = defaultdict(list)
            reachable = set()
            for i in self.scope:
                for v in values(i):
                    if v.parent not in scope:
                        reachable.add(i)
                    else:
                        reverse[v.parent].append(i)
            queue = deque(reachable)
            while queue:
                for i in reverse[queue.popleft()]:
                    if i not in reachable:
                        reachable.add(i)
                        queue.append(i)
            return len(reachable) == len(scope)
        if self.kind == 'root':
            groups = [{v.parent == -1 for v in values(i)} for i in self.scope]
            return sum(g == {True} for g in groups) <= 1 <= sum(True in g for g in groups)
        owner, variant, _ = self.key
        groups = [{v.slot == self.key for v in values(i)} for i in self.scope if i != owner]
        low, high = sum(g == {True} for g in groups), sum(True in g for g in groups)
        for v in values(owner):
            active = v.variant == variant
            if low <= int(active) and high >= int(active and self.required):
                return True
        return False


def cyclic_components(domains):
    graph = {i: {v.parent for v in d if v.parent >= 0} for i, d in domains.items()}
    reverse = defaultdict(set)
    for i, adjacent in graph.items():
        for j in adjacent:
            reverse[j].add(i)
    order, seen = [], set()
    for start in graph:
        if start in seen:
            continue
        seen.add(start)
        stack = [(start, iter(graph[start]))]
        while stack:
            i, it = stack[-1]
            j = next(it, None)
            if j is None:
                order.append(i)
                stack.pop()
            elif j not in seen:
                seen.add(j)
                stack.append((j, iter(graph[j])))
    seen.clear()
    for start in reversed(order):
        if start in seen:
            continue
        part, queue = {start}, [start]
        seen.add(start)
        while queue:
            for j in reverse[queue.pop()]:
                if j not in seen:
                    seen.add(j)
                    part.add(j)
                    queue.append(j)
        if len(part) > 1:
            yield tuple(sorted(part))


@dataclass
class Solution:
    status: str
    fixed: dict
    components: tuple
    metrics: dict

    @property
    def assignments(self):
        return prod(len(rows) for _, rows in self.components) if self.status == 'COMPLETE' else None

    def readings(self, limit=100_000):
        if self.status != 'COMPLETE' or self.assignments > limit:
            raise Limit('incomplete or extraction limit')
        out = set()
        for rows in product(*(rows for _, rows in self.components)):
            selected = dict(self.fixed)
            for (variables, _), row in zip(self.components, rows):
                selected.update(zip(variables, row))
            out.add(Reading(tuple(sorted((i, v.features) for i, v in selected.items())),
                            frozenset((v.parent, v.relation, i) for i, v in selected.items() if v.parent >= 0)))
        return frozenset(out)


class CSP:
    def __init__(self, budget=1_000_000, seconds=10):
        self.budget, self.deadline = budget, perf_counter() + seconds
        self.metrics = dict(unify_calls=0, support_checks=0, search_states=0, domain_values=0,
                            stored_rows=0, stored_values=0, factors=0, components=0, largest_component=0)

    def tick(self, name):
        self.metrics[name] += 1
        if sum(self.metrics[k] for k in ('unify_calls','support_checks','search_states')) > self.budget or perf_counter() > self.deadline:
            raise Limit('search budget')

    def compile(self, data, root_kind):
        by_kind, slot_rows = defaultdict(list), []
        d = {i: [] for i in range(len(data))}
        for i, variants in enumerate(data):
            for v, (kind, features, slots) in enumerate(variants):
                by_kind[kind].append((i,v,features))
                if kind == root_kind:
                    d[i].append(Value(v,-1,None,features))
                for j,s in enumerate(dict.fromkeys(slots)):
                    if s.owner != i:
                        raise ValueError('invalid slot owner')
                    slot_rows.append(((i,v,j),s))
        factors = []
        for key,s in slot_rows:
            owner = key[0]
            children = set()
            for i,v,features in by_kind[s.kind]:
                if i == owner:
                    continue
                self.tick('unify_calls')
                merged = unify(features,s.constraints)
                if merged is not None:
                    d[i].append(Value(v,owner,key,merged,s.relation))
                    children.add(i)
            factors.append(Factor('slot', tuple(sorted(children | {owner})), key, s.required))
        d = {i: tuple(dict.fromkeys(v)) for i,v in d.items()}
        self.metrics['domain_values'] = sum(map(len,d.values()))
        factors.append(Factor('root',tuple(i for i,v in d.items() if any(x.parent == -1 for x in v))))
        factors.extend(Factor('cycle',part) for part in cyclic_components(d))
        self.metrics['factors'] = len(factors)
        return d, factors

    def propagate(self, d, factors):
        incidence = defaultdict(set)
        for j,f in enumerate(factors):
            for i in f.scope:
                incidence[i].add(j)
        pending = deque(range(len(factors)))
        queued = set(pending)
        while pending:
            j = pending.popleft()
            queued.remove(j)
            f = factors[j]
            self.tick('support_checks')
            if not f.supports(d):
                return False
            for i in f.scope:
                if len(d[i]) <= 1:
                    continue
                kept = []
                for v in d[i]:
                    self.tick('support_checks')
                    if f.supports(d,(i,v)):
                        kept.append(v)
                if not kept:
                    return False
                if len(kept) != len(d[i]):
                    d[i] = tuple(kept)
                    for q in sorted(incidence[i] - queued):
                        queued.add(q)
                        pending.append(q)
        return True

    def solve(self, data, root_kind='V'):
        try:
            d, factors = self.compile(data, root_kind)
            if not d or any(not v for v in d.values()) or not self.propagate(d,factors):
                return Solution('NO_SOLUTION',{},(),self.metrics)
            fixed = {i:v[0] for i,v in d.items() if len(v)==1}
            active = set(d)-set(fixed)
            incidence = defaultdict(set)
            scopes = []
            for j,f in enumerate(factors):
                scope = {i for i in f.scope if i in active and len({f.projection(i,v) for v in d[i]}) > 1}
                scopes.append(scope)
                for i in scope:
                    incidence[i].add(j)
            components = []
            self.metrics['stored_values'] = len(fixed)
            while active:
                start = min(active)
                part, ids, queue = {start}, set(), [start]
                active.remove(start)
                while queue:
                    for j in sorted(incidence[queue.pop()] - ids):
                        ids.add(j)
                        new = scopes[j] & active
                        active.difference_update(new)
                        part.update(new)
                        queue.extend(sorted(new))
                variables = tuple(sorted(part))
                local_factors = [factors[j] for j in sorted(ids)]
                scope = part.union(*(set(f.scope) for f in local_factors))
                rows = []
                self.metrics['largest_component'] = max(self.metrics['largest_component'],len(part))
                def search(local):
                    self.tick('search_states')
                    if not self.propagate(local,local_factors):
                        return
                    choices = [i for i in variables if len(local[i])>1]
                    if not choices:
                        rows.append(tuple(local[i][0] for i in variables))
                        self.metrics['stored_rows'] += 1
                        self.metrics['stored_values'] += len(variables)
                        return
                    i = min(choices,key=lambda i:(len(local[i]),i))
                    for value in local[i]:
                        search({**local,i:(value,)})
                search({i:d[i] for i in scope})
                if not rows:
                    return Solution('NO_SOLUTION',{},(),self.metrics)
                components.append((variables,tuple(rows)))
                self.metrics['components'] += 1
            return Solution('COMPLETE',fixed,tuple(components),self.metrics)
        except (Limit,MemoryError,RecursionError):
            return Solution('UNRESOLVED',{},(),self.metrics)
