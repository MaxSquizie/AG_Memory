from collections import defaultdict
from functools import lru_cache

from ah.russian_grammar.predication import _copula_agrees

from .dependencies import calendar_end, compile_links, valid_calendar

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
    "calendar_day": 4096,
    "calendar_year": 8192,
}
DATE = 128
ARGUMENT = 256
SERIES = 512
NEGATED = 1024
NEEDS_NEGATION = 2048
# Above the slot flags, remember the first half of a subject–copula pair.
CALENDAR = SLOTS["calendar_day"] | SLOTS["calendar_year"]
PAIR_SHIFT = CALENDAR.bit_length()
SLOT_MASK = (1 << PAIR_SHIFT) - 1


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
    def __init__(
        self,
        tokens,
        previous=None,
        restrictions=(),
        form_choices=(),
        required_slots=0,
        *,
        lexical=None,
        shape=None,
    ):
        self.required_slots = required_slots
        self.tokens = tokens
        forms, by_word, links, roots, self.has_predicate, self.checks = compile_links(
            tokens, previous, lexical=lexical
        )
        if shape is not None:
            from .syntax_selection import dependency_arc

            source_roots, edges = shape
            roots = {k for k in roots if forms[k][0] in source_roots}

            def matches(link):
                h, a = forms[link.head]
                d, b = forms[link.dependent]
                arc = dependency_arc(h, d, link.label, a, b, source_roots[0])
                return arc is not None and (h, d, arc.label) in edges

            links = {link for link in links if matches(link)}
        self.forms = forms
        self.links = frozenset(links)
        self.roots = roots
        self.form_choices = tuple(form_choices)
        selected_forms = dict(form_choices)
        self.restrictions = tuple(restrictions)
        constraints = {
            i: e if isinstance(e, frozenset) else frozenset((e,))
            for i, e in restrictions
        }
        self.reused = 0
        self.spans = {}
        self.count = 0
        self.local = [set() for _ in tokens]
        outgoing = defaultdict(list)
        for link in links:
            h = forms[link.head][0]
            d = forms[link.dependent][0]
            self.local[d].add((h + 1, link.label, link.rule))
            if d not in constraints or (h + 1, link.label) in constraints[d]:
                outgoing[link.head, link.dependent].append(link)
        for root in roots:
            self.local[forms[root][0]].add((0, "root", "predicate"))
        self.local = [sorted(edges) for edges in self.local]
        self.paths = defaultdict(set)
        self.tops = []
        self.options = [set() for _ in tokens]
        self.supported_forms = [set() for _ in tokens]
        if not roots:
            self.states = 0
            self.options = [[] for _ in tokens]
            self.selected = None
            return
        spans = self.spans
        common = 0
        if (
            previous is not None
            and not restrictions
            and not previous.restrictions
            and not form_choices
            and not previous.form_choices
        ):
            for a, b in zip(previous.tokens, tokens):
                if a != b:
                    break
                common += 1
            # Appending a year or its unit can extend a previously closed date.
            for link in previous.links:
                if link.rule == "calendar_day":
                    m = previous.forms[link.head][0]
                    if m < common and calendar_end(previous.tokens, m) != calendar_end(
                        tokens, m
                    ):
                        common = m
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
            spans[i, i + 1] = {
                (i, i + 1, v, 0) for v in domain if selected_forms.get(i, v) == v
            }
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
                and key[3] & required_slots == required_slots
                and not key[3] & CALENDAR
                and (
                    forms[key[2]][1].pos != "ADJF"
                    or not self.has_predicate
                    or key[3] & 32
                )
                and not key[3] & 64
                and (not key[3] & 4 or forms[key[2]][1].pos == "NOUN")
            ):
                pos = forms[key[2]][0]
                if pos not in constraints or (0, "root") in constraints[pos]:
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
            self.supported_forms[forms[key[2]][0]].add(key[2])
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
            if (
                self.forms[dep[2]][1].pos in {"ADJF", "NOUN"}
                and dep[3] & (1 | 32)
                and link.label != "conj"
            ):
                continue
            if link.requires == "calendar":
                if dep[1] - dep[0] == 4 and not dep[3] & SLOTS["calendar_year"]:
                    continue
                if not dep[3] & SLOTS["calendar_day"] or not valid_calendar(
                    self.tokens, dep[0], dep[1], self.forms[dep[2]][0]
                ):
                    continue
            elif dep[3] & CALENDAR:
                continue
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
            if slot in (1, 32) and self.forms[head[2]][1].pos in {
                "ADJF",
                "ADJS",
                "PRTS",
            }:
                other = flags >> PAIR_SHIFT
                if other:
                    first, second = self.forms[other - 1][1], self.forms[dep[2]][1]
                    copula, subject = (second, first) if slot == 32 else (first, second)
                    if (
                        copula.number
                        and subject.number
                        and not _copula_agrees(copula, subject)
                    ):
                        continue
                    slot_flags = flags & SLOT_MASK
                else:
                    slot_flags = flags | ((dep[2] + 1) << PAIR_SHIFT)
            else:
                slot_flags = flags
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
            key = (lo, hi, head[2], slot_flags | slot)
            cells.add(key)
            self.paths[key].add((head, dep, link.label))

    def restrict(self, index, edge):
        return self.restrict_edges(index, frozenset((edge,)))

    def restrict_edges(self, index, edges):
        if not edges or not edges.issubset(self.options[index]):
            raise ValueError("UNSUPPORTED_DEPENDENCY")
        return Forest(
            self.tokens,
            previous=self,
            required_slots=self.required_slots,
            restrictions=(*self.restrictions, (index, edges)),
            form_choices=self.form_choices,
        )

    def restrict_form(self, index, form_id):
        if form_id not in self.supported_forms[index]:
            raise ValueError("UNSUPPORTED_FORM")
        return Forest(
            self.tokens,
            previous=self,
            required_slots=self.required_slots,
            restrictions=self.restrictions,
            form_choices=(*self.form_choices, (index, form_id)),
        )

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
