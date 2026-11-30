from dataclasses import dataclass
from itertools import product
from pathlib import Path


@dataclass(frozen=True)
class Morph:
    lemma: str
    pos: str
    case: str = ''
    number: str = ''
    gender: str = ''
    person: str = ''
    transitivity: str = ''
    raw_tag: str = ''
    source: str = 'fixture'


@dataclass(frozen=True)
class Arc:
    head: int
    dependent: int
    label: str
    head_reading: int
    dependent_reading: int


def load_frames(path):
    frames = {}
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        lemma, label, case = line.split('\t')
        frames.setdefault(lemma, set()).add((label, case))
    return {lemma: tuple(sorted(rows)) for lemma, rows in frames.items()}


def agrees(a, b, fields):
    return all(not getattr(a, k) or not getattr(b, k) or getattr(a, k) == getattr(b, k) for k in fields)


def relations(h, d, frames):
    if h.pos == 'VERB' and d.pos in {'NOUN', 'PROPN', 'PRON'}:
        if d.case == 'Nom' and agrees(h, d, ('number', 'gender', 'person')):
            yield 'nsubj'
        if h.transitivity == 'tran' and d.case == 'Acc':
            yield 'obj'
        for label, case in frames.get(h.lemma, ()):
            if d.case == case:
                yield label
    if h.pos in {'NOUN', 'PROPN'}:
        if d.pos == 'ADJ' and agrees(h, d, ('case', 'number', 'gender')):
            yield 'amod'
        if d.pos in {'NOUN', 'PROPN'} and d.case == 'Gen':
            yield 'nmod'


def evaluate_pair(domains, a, b, frames):
    arcs = set()
    checks = 0
    for head, dep in ((a, b), (b, a)):
        for (hi, h), (di, d) in product(enumerate(domains[head]), enumerate(domains[dep])):
            checks += 1
            for label in relations(h, d, frames):
                arcs.add(Arc(head, dep, label, hi, di))
    return arcs, checks


class PrefixPairs:
    def __init__(self, frames):
        self.frames = frames
        self.domains = []
        self.versions = []
        self.arcs = set()
        self.checked = []
        self.check_versions = []
        self.reading_checks = 0

    def _check(self, a, b):
        arcs, checks = evaluate_pair(self.domains, a, b, self.frames)
        self.checked.append((a, b))
        self.check_versions.append((a, b, self.versions[a], self.versions[b]))
        self.reading_checks += checks
        self.arcs.update(arcs)

    def append(self, readings):
        new = len(self.domains)
        self.domains.append(tuple(readings))
        self.versions.append(0)
        for old in range(new):
            self._check(old, new)

    def replace_readings(self, index, readings):
        readings = tuple(readings)
        if self.domains[index] == readings:
            return
        self.domains[index] = readings
        self.versions[index] += 1
        self.arcs = {a for a in self.arcs if index not in (a.head, a.dependent)}
        for other in range(len(self.domains)):
            if other != index:
                self._check(*sorted((other, index)))


def batch_arcs(domains, frames):
    return {Arc(h, d, label, hi, di)
            for h in range(len(domains)) for d in range(len(domains)) if h != d
            for hi, head in enumerate(domains[h]) for di, dep in enumerate(domains[d])
            for label in relations(head, dep, frames)}


def complete_assignments(domains, arcs, required):
    result = set()
    for reading_ids in product(*(range(len(d)) for d in domains)):
        forms = tuple(d[i] for d, i in zip(domains, reading_ids))
        roots = [i for i, form in enumerate(forms) if form.pos == 'VERB']
        if len(roots) != 1:
            continue
        root, = roots
        deps = [i for i in range(len(forms)) if i != root]
        choices = [tuple(a for a in arcs if a.dependent == i and reading_ids[a.head] == a.head_reading and reading_ids[i] == a.dependent_reading) for i in deps]
        for chosen in product(*choices):
            direct = [a.label for a in chosen if a.head == root]
            if any(direct.count(label) != 1 for label in required):
                continue
            if any(direct.count(label) > 1 for label in ('nsubj', 'obj', 'iobj')):
                continue
            reached = {root}
            while True:
                nxt = reached | {a.dependent for a in chosen if a.head in reached}
                if nxt == reached:
                    break
                reached = nxt
            if len(reached) == len(forms):
                result.add((reading_ids, root, frozenset(chosen)))
    return frozenset(result)


def complete_fixture(prefix, required):
    return frozenset(frozenset((prefix.domains[a.head][ids[a.head]].lemma, a.label, prefix.domains[a.dependent][ids[a.dependent]].lemma) for a in arcs)
                     for ids, _, arcs in complete_assignments(prefix.domains, prefix.arcs, required))


def structural_projection(assignments):
    return frozenset(frozenset({(root, -1, 'root')} | {(a.dependent, a.head, a.label) for a in arcs})
                     for _, root, arcs in assignments)
