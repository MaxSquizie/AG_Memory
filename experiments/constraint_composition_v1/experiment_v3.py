from collections import defaultdict, deque
from dataclasses import dataclass
from functools import lru_cache
from itertools import product
from random import Random
from time import perf_counter
from boundary import InputState, Reading, ExtractionLimit
from core import Slot, domains, unify


def intervals(mask):
    return (mask & ~(mask << 1)).bit_count()


@dataclass(frozen=True)
class Node:
    mask: int
    head: int
    kind: str
    features: tuple
    slots: frozenset


class IntervalChart(InputState):
    def __init__(self, k, budget=100_000):
        super().__init__()
        if k is not None and k < 1:
            raise ValueError('invalid interval cap')
        self.k, self.budget = k, budget
        self.work = self.cut = 0
        self.exhausted = False
        self.items, self.ids, self.agenda = [], {}, deque()
        self.edges = defaultdict(set)
        self.waiting = defaultdict(set)
        self.complete = defaultdict(set)
        self.seen = set()

    def spend(self):
        if self.work >= self.budget:
            self.exhausted = True
            return False
        self.work += 1
        return True

    def pack(self, node, edge):
        if node in self.ids and edge in self.edges[self.ids[node]]:
            return
        if not self.spend():
            return
        if node not in self.ids:
            i = len(self.items)
            self.ids[node] = i
            self.items.append(node)
            self.agenda.append(i)
            for slot in node.slots:
                self.waiting[slot.kind].add(i)
            if not any(s.required for s in node.slots):
                self.complete[node.kind].add(i)
        self.edges[self.ids[node]].add(edge)

    def introduce(self, token, kind, features=(), slots=(), source='lexicon'):
        self.accept(token)
        if any(s.owner != token for s in slots):
            raise ValueError('slot owner must be lexical head')
        self.pack(Node(1 << token, token, kind, features, frozenset(slots)), ('lexical', source))

    def saturate(self):
        while self.agenda and not self.exhausted:
            i = self.agenda.popleft()
            node = self.items[i]
            pairs = {(i, j) for s in node.slots for j in self.complete[s.kind]}
            if not any(s.required for s in node.slots):
                pairs.update((j, i) for j in self.waiting[node.kind])
            for h, c in sorted(pairs):
                if (h, c) in self.seen:
                    continue
                if not self.spend():
                    return
                self.seen.add((h, c))
                host, child = self.items[h], self.items[c]
                if host.mask & child.mask:
                    continue
                mask = host.mask | child.mask
                for s in sorted(host.slots, key=lambda x: (x.owner, x.relation, x.kind)):
                    if s.kind != child.kind:
                        continue
                    if not self.spend():
                        return
                    features = unify(child.features, s.constraints)
                    if features is None:
                        continue
                    if self.k is not None and intervals(mask) > self.k:
                        self.cut += 1
                        continue
                    self.pack(Node(mask, host.head, host.kind, host.features, host.slots - {s}),
                              ('compose', h, c, s, features))
                    if self.exhausted:
                        return

    def seal(self, root_kind, extraction_budget=100_000):
        if self.exhausted or self.agenda or not self.ready():
            return 'UNRESOLVED', frozenset()
        remaining = extraction_budget

        def spend():
            nonlocal remaining
            if remaining <= 0:
                raise ExtractionLimit
            remaining -= 1

        @lru_cache(None)
        def unpack(i):
            node = self.items[i]
            out = set()
            for edge in self.edges[i]:
                spend()
                if edge[0] == 'lexical':
                    out.add(Reading(((node.head, node.features),), frozenset()))
                else:
                    _, h, c, slot, features = edge
                    for a in unpack(h):
                        for b in unpack(c):
                            spend()
                            facts = dict(a.facts + b.facts)
                            facts[self.items[c].head] = features
                            out.add(Reading(tuple(sorted(facts.items())), a.links | b.links | {(slot.owner, slot.relation, self.items[c].head)}))
            return frozenset(out)

        try:
            readings = set()
            for i, node in enumerate(self.items):
                if node.kind == root_kind and node.mask == (1 << len(self.tokens)) - 1 and not any(s.required for s in node.slots):
                    readings.update(unpack(i))
        except (ExtractionLimit, RecursionError):
            return 'UNRESOLVED', frozenset()
        if not readings:
            return 'UNRESOLVED', frozenset()
        prefix = 'FRAGMENT' if not self.cut else 'BOUNDED'
        return prefix + ('_UNIQUE' if len(readings) == 1 else '_AMBIGUOUS'), frozenset(readings)


def tree_oracle(data, root_kind='V'):
    out = set()
    n = len(data)
    for variants in product(*data):
        for root, (kind, _, _) in enumerate(variants):
            if kind != root_kind:
                continue
            children = [i for i in range(n) if i != root]
            choices = []
            for i in children:
                ck, cf, _ = variants[i]
                choices.append([(h, s, f) for h, (_, _, slots) in enumerate(variants) if h != i
                                for s in slots if s.kind == ck and (f := unify(cf, s.constraints)) is not None])
            required = {s for _, _, slots in variants for s in slots if s.required}
            for selected in product(*choices):
                used = {s for _, s, _ in selected}
                if len(used) != len(children) or not required <= used:
                    continue
                parents = {i: h for i, (h, _, _) in zip(children, selected)}
                for i in children:
                    seen = set()
                    while i != root and i not in seen:
                        seen.add(i)
                        i = parents[i]
                    if i != root:
                        break
                else:
                    facts = [(root, variants[root][1])] + [(i, f) for i, (_, _, f) in zip(children, selected)]
                    out.add(Reading(tuple(sorted(facts)), frozenset((h, s.relation, i) for i, (h, s, _) in zip(children, selected))))
    return frozenset(out)


def widths(reading):
    children = defaultdict(list)
    tokens = {i for i, _ in reading.facts}
    dependents = set()
    for h, _, c in reading.links:
        children[h].append(c)
        dependents.add(c)
    root, = tokens - dependents

    def visit(h):
        results = [visit(c) for c in children[h]]
        masks = [r[0] for r in results]
        total = (1 << h) | sum(masks)
        costs = {0: 1}
        unions = {0: 1 << h}
        for subset in range(1, 1 << len(masks)):
            bit = subset & -subset
            unions[subset] = unions[subset ^ bit] | masks[bit.bit_length()-1]
            costs[subset] = max(intervals(unions[subset]), min(costs[subset ^ (1 << j)] for j in range(len(masks)) if subset & (1 << j)))
        return total, max([intervals(total)] + [r[1] for r in results]), max([costs[(1 << len(masks))-1]] + [r[2] for r in results])

    _, tree, derivation = visit(root)
    return tree, derivation


def random_small(rng, n):
    root = rng.randrange(n)
    return [((('V' if i == root else 'NP'), domains(case=[rng.choice(('nom','acc'))]),
              tuple(Slot(i, f'r{j}', 'NP', domains(case=[rng.choice(('nom','acc'))]), rng.choice((True,False))) for j in range(rng.randrange(3)))),) for i in range(n)]


def random_large(rng, n):
    order = list(range(n))
    rng.shuffle(order)
    root = order[0]
    slots = defaultdict(list)
    for j, child in enumerate(order[1:], 1):
        for parent in rng.sample(order[:j], min(j, 2)):
            slots[parent].append(Slot(parent, f'r{child}', f'X{child}', required=False))
    return [((('V' if i == root else f'X{i}'), (), tuple(slots[i])),) for i in range(n)]


def run(data, k, budget=100_000):
    start = perf_counter()
    c = IntervalChart(k, budget)
    for i, variants in enumerate(data):
        c.begin_token(i)
        for kind, features, slots in variants:
            c.introduce(i, kind, features, slots)
        c.finish_token(i)
        c.saturate()
        if c.exhausted:
            break
    else:
        c.end_input()
    status, readings = c.seal('V')
    return dict(nodes=len(c.items), max_intervals=max((intervals(x.mask) for x in c.items), default=0), cut=c.cut, work=c.work, status=status, readings=len(readings), seconds=round(perf_counter()-start, 4)), readings
