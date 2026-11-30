from collections import defaultdict, deque
from dataclasses import dataclass, replace
from boundary import InputState, Reading, ExtractionLimit, classify
from core import unify


@dataclass(frozen=True)
class Span:
    start: int
    stop: int
    head: int
    kind: str
    features: tuple
    slots: frozenset


class SpanChart(InputState):
    def __init__(self, budget=100_000):
        super().__init__()
        self.budget = budget
        self.work = 0
        self.exhausted = False
        self.items = []
        self.ids = {}
        self.edges = defaultdict(set)
        self.agenda = deque()
        self.starts = defaultdict(set)
        self.stops = defaultdict(set)
        self.seen = set()

    def spend(self):
        if self.work >= self.budget:
            self.exhausted = True
            return False
        self.work += 1
        return True

    def pack(self, item, edge):
        if item in self.ids and edge in self.edges[self.ids[item]]:
            return
        if not self.spend():
            return
        if item not in self.ids:
            i = len(self.items)
            self.ids[item] = i
            self.items.append(item)
            self.agenda.append(i)
            self.starts[item.start].add(i)
            self.stops[item.stop].add(i)
        self.edges[self.ids[item]].add(edge)

    def introduce(self, token, kind, features=(), slots=(), source='lexicon'):
        self.accept(token)
        if any(s.owner != token for s in slots):
            raise ValueError('slot owner must be lexical head')
        self.pack(Span(token, token+1, token, kind, features, frozenset(slots)), ('lexical', source))

    def saturate(self):
        while self.agenda and not self.exhausted:
            i = self.agenda.popleft()
            item = self.items[i]
            neighbors = self.stops[item.start] | self.starts[item.stop]
            for j in sorted(neighbors):
                for h, c in ((i, j), (j, i)):
                    if (h, c) in self.seen:
                        continue
                    self.seen.add((h, c))
                    if not self.spend():
                        return
                    host, child = self.items[h], self.items[c]
                    if any(s.required for s in child.slots):
                        continue
                    for slot in sorted(host.slots, key=repr):
                        if slot.kind != child.kind:
                            continue
                        if not self.spend():
                            return
                        features = unify(child.features, slot.constraints)
                        if features is None:
                            continue
                        result = replace(host, start=min(host.start, child.start), stop=max(host.stop, child.stop), slots=host.slots-{slot})
                        self.pack(result, ('compose', h, c, slot, features))
                        if self.exhausted:
                            return

    def seal(self, root_kind, extraction_budget=100_000):
        if self.exhausted or self.agenda or not self.ready():
            return 'UNRESOLVED', frozenset()
        memo = {}
        remaining = extraction_budget

        def spend():
            nonlocal remaining
            if remaining <= 0:
                raise ExtractionLimit
            remaining -= 1

        def unpack(i):
            if i in memo:
                return memo[i]
            item = self.items[i]
            readings = set()
            for edge in self.edges[i]:
                spend()
                if edge[0] == 'lexical':
                    readings.add(Reading(((item.head, item.features),), frozenset()))
                    continue
                _, h, c, slot, features = edge
                for left in unpack(h):
                    for right in unpack(c):
                        spend()
                        facts = dict(left.facts + right.facts)
                        facts[self.items[c].head] = features
                        readings.add(Reading(tuple(sorted(facts.items())), left.links | right.links | {(slot.owner, slot.relation, self.items[c].head)}))
            memo[i] = readings
            return readings

        try:
            readings = set()
            for i, item in enumerate(self.items):
                if item.start == 0 and item.stop == len(self.tokens) and item.kind == root_kind and not any(s.required for s in item.slots):
                    readings.update(unpack(i))
        except (ExtractionLimit, RecursionError):
            return 'UNRESOLVED', frozenset()
        status, result = classify(readings)
        return status.replace('FRAGMENT_', 'PROJECTIVE_'), result
