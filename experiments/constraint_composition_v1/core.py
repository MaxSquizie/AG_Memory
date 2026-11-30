from collections import defaultdict, deque
from dataclasses import dataclass, replace
from boundary import InputState, Reading, classify


def domains(**values):
    return tuple(sorted((k, frozenset(v)) for k, v in values.items()))


def unify(left, right):
    result = dict(left)
    if any(not values for values in result.values()):
        return None
    for key, values in right:
        result[key] = result[key] & values if key in result else values
        if not result[key]:
            return None
    return tuple(sorted(result.items()))


@dataclass(frozen=True)
class Slot:
    owner: int
    relation: str
    kind: str
    constraints: tuple = ()
    required: bool = True


@dataclass(frozen=True)
class Item:
    head: int
    kind: str
    facts: tuple
    slots: frozenset
    links: frozenset = frozenset()

    @property
    def coverage(self):
        return frozenset(i for i, _ in self.facts)


def propagate(item, target, constraints):
    facts = dict(item.facts)
    if target not in facts:
        raise ValueError('unknown target')
    value = unify(facts[target], constraints)
    if value is None:
        return None
    facts[target] = value
    return replace(item, facts=tuple(sorted(facts.items())))


def compose(host, child, slot):
    if slot not in host.slots or child.kind != slot.kind or host.coverage & child.coverage:
        return None
    child = propagate(child, child.head, slot.constraints)
    if child is None:
        return None
    return Item(host.head, host.kind, tuple(sorted(host.facts + child.facts)),
                (host.slots - {slot}) | child.slots,
                host.links | child.links | {(slot.owner, slot.relation, child.head)})


class Chart(InputState):
    def __init__(self, budget=100_000):
        super().__init__()
        self.budget = budget
        self.work = 0
        self.exhausted = False
        self.items = []
        self.ids = {}
        self.edges = defaultdict(set)
        self.agenda = deque()
        self.heads = defaultdict(set)
        self.waiting = defaultdict(set)
        self.seen = set()

    def spend(self):
        if self.work >= self.budget:
            self.exhausted = True
            return False
        self.work += 1
        return True

    def pack(self, item, edge):
        if item in self.ids and edge in self.edges[self.ids[item]]:
            return self.ids[item]
        if not self.spend():
            return None
        if item not in self.ids:
            index = len(self.items)
            self.ids[item] = index
            self.items.append(item)
            self.agenda.append(index)
            self.heads[item.kind].add(index)
            for slot in item.slots:
                self.waiting[slot.kind].add(index)
        index = self.ids[item]
        self.edges[index].add(edge)
        return index

    def introduce(self, token, kind, features=(), slots=(), source='lexicon'):
        self.accept(token)
        if any(s.owner != token for s in slots):
            raise ValueError('slot owner must be lexical head')
        return self.pack(Item(token, kind, ((token, features),), frozenset(slots)),
                         ('lexical', token, source))

    def saturate(self):
        while self.agenda and not self.exhausted:
            index = self.agenda.popleft()
            item = self.items[index]
            pairs = {(index, j) for s in item.slots for j in self.heads[s.kind]}
            pairs |= {(j, index) for j in self.waiting[item.kind]}
            for h, c in sorted(pairs):
                host, child = self.items[h], self.items[c]
                for slot in sorted(host.slots, key=lambda s: (s.owner, s.relation, s.kind, repr(s.constraints), s.required)):
                    if child.kind != slot.kind or (h, c, slot) in self.seen:
                        continue
                    if not self.spend():
                        return
                    self.seen.add((h, c, slot))
                    result = compose(host, child, slot)
                    if result is not None:
                        self.pack(result, ('compose', h, c, slot))
                        if self.exhausted:
                            return

    def seal(self, root_kind, extraction_budget=100_000):
        if self.exhausted or self.agenda or not self.ready():
            return 'UNRESOLVED', frozenset()
        readings = set()
        for i in self.heads[root_kind]:
            item = self.items[i]
            if item.coverage == self.tokens and not any(s.required for s in item.slots):
                if len(readings) >= extraction_budget:
                    return 'UNRESOLVED', frozenset()
                readings.add(Reading(item.facts, item.links))
        return classify(readings)
