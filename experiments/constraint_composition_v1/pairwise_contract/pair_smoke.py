from dataclasses import dataclass
from itertools import product


@dataclass(frozen=True)
class Morph:
    lemma: str
    pos: str
    case: str = ''
    number: str = ''
    gender: str = ''
    person: str = ''


@dataclass(frozen=True)
class Arc:
    head: int
    dependent: int
    label: str
    head_reading: int
    dependent_reading: int


def agrees(a, b, fields):
    return all(not getattr(a, k) or not getattr(b, k) or getattr(a, k) == getattr(b, k) for k in fields)


def relations(h, d, frames):
    if h.pos == 'VERB' and d.pos in {'NOUN', 'PROPN', 'PRON'}:
        if d.case == 'Nom' and agrees(h, d, ('number', 'gender', 'person')):
            yield 'nsubj'
        for label, case in frames.get(h.lemma, ()):
            if d.case == case:
                yield label
    if h.pos in {'NOUN', 'PROPN'}:
        if d.pos == 'ADJ' and agrees(h, d, ('case', 'number', 'gender')):
            yield 'amod'
        if d.pos in {'NOUN', 'PROPN'} and d.case == 'Gen':
            yield 'nmod'


class PrefixPairs:
    def __init__(self, frames):
        self.frames = frames
        self.domains = []
        self.arcs = set()
        self.checked = []

    def append(self, readings):
        new = len(self.domains)
        self.domains.append(tuple(readings))
        for old in range(new):
            self.checked.append((old, new))
            for head, dep in ((old, new), (new, old)):
                for (hi, h), (di, d) in product(enumerate(self.domains[head]), enumerate(self.domains[dep])):
                    for label in relations(h, d, self.frames):
                        self.arcs.add(Arc(head, dep, label, hi, di))


def complete_fixture(prefix, required):
    result = set()
    for reading_ids in product(*(range(len(d)) for d in prefix.domains)):
        forms = tuple(d[i] for d, i in zip(prefix.domains, reading_ids))
        roots = [i for i, form in enumerate(forms) if form.pos == 'VERB']
        if len(roots) != 1:
            continue
        root, = roots
        deps = [i for i in range(len(forms)) if i != root]
        choices = [tuple(a for a in prefix.arcs if a.dependent == i and reading_ids[a.head] == a.head_reading and reading_ids[i] == a.dependent_reading) for i in deps]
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
                result.add(frozenset((forms[a.head].lemma, a.label, forms[a.dependent].lemma) for a in chosen))
    return frozenset(result)
