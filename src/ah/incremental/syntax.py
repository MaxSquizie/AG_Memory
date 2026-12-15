from collections import defaultdict
from functools import lru_cache

from .dependencies import compile_links


SLOTS = {
    "nsubj": 1,
    "nsubj:pass": 1,
    "obj": 2,
    "case": 4,
    "nummod:gov": 8,
    "cc": 16,
    "cop": 32,
    "aux:pass": 32,
    "mark": 64,
}
DATE = 128
ARGUMENT = 256
SERIES = 512
NEGATED = 1024
NEEDS_NEGATION = 2048


def complete(flags):
    return not flags & NEEDS_NEGATION or bool(flags & NEGATED)


def allowed(requirement, flags):
    if requirement == "series":
        return bool(flags & SERIES)
    if requirement == "marked":
        return bool(flags & 64)
    if requirement == "cc":
        return bool(flags & 16)
    if requirement == "bare":
        return not flags & 4
    if requirement == "simple":
        return not flags & ARGUMENT
    if requirement == "case":
        return bool(flags & 4)
    if requirement == "date":
        return flags & (DATE | 4) == DATE | 4
    if requirement == "count":
        return bool(flags & 8) and not flags & 4
    return True


class Forest:
    def __init__(self, tokens, previous=None, restrictions=()):
        self.tokens = tokens
        forms, by_word, links, roots, self.has_predicate, self.checks = compile_links(
            tokens, previous
        )
        self.forms = forms
        self.links = frozenset(links)
        self.roots = roots
        self.restrictions = tuple(restrictions)
        constraints = dict(restrictions)
        self.reused = 0
        self.spans = {}
        self.count = 0
        self.local = [set() for _ in tokens]
        outgoing = defaultdict(list)
        for link in links:
            h = forms[link.head][0]
            d = forms[link.dependent][0]
            self.local[d].add((h + 1, link.label, link.rule))
            if d not in constraints or constraints[d] == (h + 1, link.label):
                outgoing[link.head, link.dependent].append(link)
        for root in roots:
            self.local[forms[root][0]].add((0, "root", "predicate"))
        self.local = [sorted(edges) for edges in self.local]
        self.paths = defaultdict(set)
        self.tops = []
        self.options = [set() for _ in tokens]
        if not roots:
            self.states = 0
            self.options = [[] for _ in tokens]
            self.selected = None
            return
        spans = self.spans
        common = 0
        if previous is not None and not restrictions and not previous.restrictions:
            for a, b in zip(previous.tokens, tokens):
                if a != b:
                    break
                common += 1
            previous_forms = [pair for pair in previous.forms if pair[0] < common]
            if previous_forms != [pair for pair in forms if pair[0] < common]:
                common = 0
            limit = len(previous_forms)
            for link in links ^ previous.links:
                if max(link.head, link.dependent) < limit:
                    common = min(
                        common, max(forms[link.head][0], forms[link.dependent][0])
                    )
            for key, paths in previous.paths.items():
                if key[1] <= common:
                    self.paths[key] = paths
        for i, domain in enumerate(by_word):
            spans[i, i + 1] = {(i, i + 1, v, 0) for v in domain}
        n = len(tokens)
        for size in range(2, n + 1):
            for lo in range(n - size + 1):
                hi = lo + size
                if hi <= common and (lo, hi) in previous.spans:
                    spans[lo, hi] = previous.spans[lo, hi]
                    self.reused += 1
                    continue
                cells = spans[lo, hi] = set()
                for mid in range(lo + 1, hi):
                    for left in spans[lo, mid]:
                        for right in spans[mid, hi]:
                            self.join(left, right, lo, hi, outgoing, cells)
                            if forms[right[2]][0] == hi - 1:
                                self.join(right, left, lo, hi, outgoing, cells)
        self.states = sum(map(len, spans.values()))
        for key in spans.get((0, n), ()):
            if (
                key[2] in roots
                and complete(key[3])
                and not key[3] & 64
                and (not key[3] & 4 or forms[key[2]][1].pos == "NOUN")
            ):
                pos = forms[key[2]][0]
                if pos not in constraints or constraints[pos] == (0, "root"):
                    self.tops.append(key)

        @lru_cache(None)
        def count(key):
            if key[1] - key[0] == 1:
                return 1
            return sum(count(h) * count(d) for h, d, _ in self.paths[key])

        self.count = sum(count(key) for key in self.tops)
        count.cache_clear()
        seen = set()
        todo = list(self.tops)
        for key in todo:
            self.options[forms[key[2]][0]].add((0, "root"))
        while todo:
            key = todo.pop()
            if key in seen:
                continue
            seen.add(key)
            for head, dep, label in self.paths.get(key, ()):
                self.options[forms[dep[2]][0]].add((forms[head[2]][0] + 1, label))
                todo.extend((head, dep))
        self.options = [sorted(edges) for edges in self.options]
        self.selected = (
            [e[0] for e in self.options]
            if self.tops and all(len(e) == 1 for e in self.options)
            else None
        )

    def join(self, head, dep, lo, hi, outgoing, cells):
        if not complete(dep[3]):
            return
        flags = head[3]
        for link in outgoing.get((head[2], dep[2]), ()):
            if link.requires == "hyphen" and (
                dep[0] != self.forms[dep[2]][0] - 1 or dep[3] & 4
            ):
                continue
            if link.requires == "leaf" and dep[1] - dep[0] != 1:
                continue
            if dep[3] & 64 and link.label not in {"advcl", "ccomp", "acl:relcl"}:
                continue
            slot = SLOTS.get(link.label, 0)
            if slot & flags or not allowed(link.requires, dep[3]):
                continue
            if dep[3] & 16 and link.label != "conj" and dep[0] != 0:
                continue
            if link.label == "cc" and dep[0] != lo:
                continue
            if link.rule == "predicate_negation":
                slot |= NEGATED
            if link.rule == "negative_genitive":
                slot |= NEEDS_NEGATION
            if link.rule == "numeric_series":
                slot |= SERIES
            if link.rule == "numeric_attribute":
                slot |= DATE
            if link.label in {"obj", "obl", "iobj", "nsubj"}:
                slot |= ARGUMENT
            key = (lo, hi, head[2], flags | slot)
            cells.add(key)
            self.paths[key].add((head, dep, link.label))

    def restrict(self, index, edge):
        if edge not in self.options[index]:
            raise ValueError("UNSUPPORTED_DEPENDENCY")
        return Forest(self.tokens, restrictions=(*self.restrictions, (index, edge)))

    def contains(self, edges):
        if len(edges) != len(self.tokens):
            return False

        @lru_cache(None)
        def accepts(key):
            if key[1] == key[0] + 1:
                return True
            return any(
                edges[self.forms[dep[2]][0]] == (self.forms[head[2]][0] + 1, label)
                and accepts(head)
                and accepts(dep)
                for head, dep, label in self.paths[key]
            )

        return any(
            edges[self.forms[key[2]][0]] == (0, "root") and accepts(key)
            for key in self.tops
        )
