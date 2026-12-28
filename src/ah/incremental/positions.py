"""Optional positions in the ordinary dependency network.

IDs of virtual positions are antecedent IDs, stable while the remnant grows.
No virtual position is asserted by its mere availability. A content position
must lead to an overt dependent. Unanchored leaves require a separate licence.
"""

from collections import Counter, defaultdict
from dataclasses import replace
from functools import lru_cache

from ah.russian_grammar.prepositions import DASHES

from .analytic import Future
from .compiler import (
    Anchor,
    Attachment,
    Reading,
    _case_constraints,
    _nominal_group_constraints,
    _options,
    compile_prefix,
)
from .constraints import TableFactor
from .costs import charge
from .incremental_solver import IncrementalSolver
from .morphology import analyzer, original_readings
from .prefix_pairs import Occurrence, PrefixPairs, evaluate_pair


@lru_cache(maxsize=4096)
def paradigm(surface, form):
    """Keep lexical identity. Agreement is decided by ordinary arc constraints."""
    if isinstance(form, Future):
        return ((form.infinitive, surface),)
    variants = {form: surface}
    for parse in analyzer().parse(surface):
        if parse.normal_form != form.lemma or parse.tag.POS != form.pos:
            continue
        for item in parse.lexeme:
            if item.tag.POS != form.pos or item.tag.tense != form.tense:
                continue
            if item.tag.case != form.case and form.pos != "NOUN":
                continue
            for f in original_readings(Occurrence(item.word, 0, len(item.word))):
                # Inflection cannot change degree or derivational variants.
                if (f.grammemes ^ form.grammemes) & {
                    "Supr",
                    "Qual",
                    "Cmp2",
                    "Anum",
                    "Poss",
                }:
                    continue
                if (
                    f.lemma,
                    f.pos,
                    f.tense,
                    f.mood,
                    f.transitivity,
                    f.voice,
                    f.aspect,
                ) == (
                    form.lemma,
                    form.pos,
                    form.tense,
                    form.mood,
                    form.transitivity,
                    form.voice,
                    form.aspect,
                ):
                    variants.setdefault(f, item.word)
    return tuple(variants.items())


def role(r, index):
    a = next(a for a in r.arcs if a.dependent == index)
    marker = next(
        (
            m.dependent_reading.lemma
            for m in r.arcs
            if m.head == index and m.label == "case"
        ),
        None,
    )
    outer = {"counted_object": "accs", "counted_subject": "nomn"}.get(
        a.rule, a.dependent_reading.case
    )
    return a.label, outer, marker


def witness(domains, factors, target, eligible):
    """An OR chain avoids one exponential table over all possible children."""
    prev = ("support", target, -1)
    domains[prev] = (False,)
    for i, choices in eligible.items():
        key = ("support", target, i)
        domains[key] = (False, True)
        factors.append(
            TableFactor(
                (prev, ("head", i), key),
                (
                    (b, c, b or c in choices)
                    for b in domains[prev]
                    for c in domains["head", i]
                ),
            )
        )
        prev = key
    factors.append(
        TableFactor(
            (prev, ("head", target)),
            ((c is not Anchor.ABSENT, c) for c in domains["head", target]),
        )
    )


class Positions:
    def __init__(self, old, reading, *, rebind=False):
        self.rebind = rebind
        self.old = old
        self.source = reading
        (self.root,) = reading.roots
        self.predicates = set()
        self.nominal = any(a.rule == "nominal_predication" for a in reading.arcs)
        self.parents = {a.dependent: a for a in reading.arcs}
        self.virtual = frozenset(range(len(old)))
        self.prefix = PrefixPairs()
        self.engine = IncrementalSolver()
        self.surfaces = []
        self.words = []
        self.dash = None
        self.cached = None
        for i, (w, f) in enumerate(zip(old, reading.morphology, strict=True)):
            variants = (
                dict(paradigm(w.surface, f))
                if f.pos in {"NOUN", "VERB", "ADJS", "PRTS", "ADJF"}
                else {f: w.surface}
            )
            if (
                i != self.root
                and f.pos == "NOUN"
                and f.grammemes.intersection({"Name", "Surn", "Geox", "Patr"})
            ):
                variants = {f: w.surface}
            if (
                i != self.root
                and not rebind
                and not any(a.head == i and a.label == "nummod" for a in reading.arcs)
            ):
                variants = {v: s for v, s in variants.items() if v.case == f.case}
            self.surfaces.append(variants)
            self.append(replace(w, domain=tuple(variants), inherited=True))

    def append(self, w):
        self.cached = None
        if not w.inherited and w.surface in DASHES:
            self.dash = len(self.words)
            return
        offset = self.prefix.tokens[-1].end + 1 if self.words else 0
        self.prefix.append(
            Occurrence(w.surface, offset, offset + len(w.surface)), w.domain
        )
        self.words.append(w)

    def counted(self):
        # Quantity agreement is defined by the whole group. In particular
        # the adjective and the counted noun can have different numbers.
        from .nominal_projection import count_layouts
        from .prefix_pairs import Arc

        self.count_support = defaultdict(set)
        start = len(self.virtual)
        for end in range(start, len(self.words)):
            if not any(f.pos == "ADJF" for f in self.words[end].domain):
                continue
            for begin in range(start, end):
                if not any(
                    f.pos == "NUMR" or "NUMB" in f.grammemes
                    for f in self.words[begin].domain
                ):
                    continue
                for i, variants in enumerate(self.surfaces):
                    if self.source.morphology[i].pos != "NOUN":
                        continue
                    for surface in dict.fromkeys(variants.values()):
                        local = PrefixPairs()
                        for j in range(begin, end + 1):
                            local.append(
                                self.prefix.tokens[j],
                                self.words[j].domain,
                                evaluate=False,
                            )
                        offset = local.tokens[-1].end + 1
                        local.append(
                            Occurrence(surface, offset, offset + len(surface)),
                            tuple(f for f, t in variants.items() if t == surface),
                            evaluate=False,
                        )
                        for layout in count_layouts(local):
                            if layout.head != len(local.tokens) - 1 or len(
                                layout.forms
                            ) != len(local.tokens):
                                continue
                            mapping = (*range(begin, end + 1), i)
                            forms = {mapping[j]: f for j, f in layout.forms}
                            for head, label, dep in layout.edges:
                                if label != "amod":
                                    continue
                                h, d = mapping[head], mapping[dep]
                                arc = Arc(h, d, label, forms[h], forms[d], "quantity")
                                self.count_support[arc].add(
                                    (tuple(forms.items()), layout.outer.case)
                                )
                                yield arc

    def edges(self, forms, arcs):
        # A virtual host may go before or after an overt dependent. The
        # selected linear order is checked once, after absent slots vanish.
        from .predication import short_link
        from .prefix_pairs import Arc

        edges = dict.fromkeys(arcs)
        edges.update(dict.fromkeys(self.counted()))
        for form in forms[self.root]:
            short = form.pos in {"ADJS", "PRTS"}
            if not short and not self.nominal:
                continue
            if self.nominal and form.number != self.source.morphology[self.root].number:
                continue
            self.predicates.add((self.root, form))
            for j in range(len(self.virtual), len(forms)):
                for dep in forms[j]:
                    if short:
                        label = short_link(form, dep)
                        rule = "short_predication"
                    else:
                        label = (
                            "nsubj"
                            if dep.pos in {"NOUN", "NPRO"} and dep.case == "nomn"
                            else None
                        )
                        rule = "nominal_predication"
                    if label:
                        edges[Arc(self.root, j, label, form, dep, rule)] = None
        for i in sorted(self.virtual):
            for j in range(len(self.virtual), len(forms)):
                for a in evaluate_pair(0, 1, forms[j], forms[i]):
                    edge = replace(
                        a, head=(j, i)[a.head], dependent=(j, i)[a.dependent]
                    )
                    edges[edge] = None
        # Agreement with at least one available subject is necessary
        # only when the antecedent actually requires this position.
        self.agreed = set(forms[self.root])
        if any(
            a.label == "nsubj" and a.head == self.root and a.rule != "counted_subject"
            for a in self.source.arcs
        ):
            self.agreed = {
                a.head_reading
                for a in edges
                if a.head == self.root and a.label == "nsubj"
            }
        return tuple(edges)

    def relation(self, parent, arc):
        if arc.head in self.virtual and arc.head != parent.head:
            return False
        if self.rebind and arc.head not in self.virtual and parent.head == self.root:
            if parent.label.startswith("nsubj") != arc.label.startswith("nsubj"):
                return False
            # Only a new overt governor can change the syntactic role.
            return (
                arc.dependent_reading.pos == parent.dependent_reading.pos
                and arc.label not in {"case", "aux", "neg"}
            ) or arc.label == parent.label
        return parent.label == arc.label and (
            parent.label not in {"obl", "nmod"} or parent.rule == arc.rule
        )

    def constrain(self, incoming):
        for i in self.virtual:
            parent = self.parents.get(i)
            if not parent:
                incoming[i] = []
                continue
            incoming[i] = [c for c in incoming[i] if self.relation(parent, c.arc)]
        # Only a missing host can support an implicit marker. With an
        # overt host the marker needs its own transfer decision.
        for i, choices in enumerate(incoming):
            incoming[i] = [
                c
                for c in choices
                if not (
                    i in self.virtual
                    and c.arc.label == "case"
                    and c.arc.head not in self.virtual
                )
                and not (
                    c.marker
                    and c.marker.dependent in self.virtual
                    and c.marker.head not in self.virtual
                )
            ]
        # Eliminate virtual components that cannot reach a real token.
        # A marker cannot be its own reason for restoring its complement.
        active = set(range(len(self.virtual), len(incoming)))
        while True:
            extra = {
                c.arc.head
                for i in active
                for c in incoming[i]
                if c.arc.label not in {"case", "neg", "aux", "cc", "punct", "cop"}
            }
            if active.issuperset(extra):
                break
            active.update(extra)
        active.update(i for i, a in self.parents.items() if a.label in {"aux", "case"})
        for i, choices in enumerate(incoming):
            incoming[i] = [
                c
                for c in choices
                if i in active
                and c.arc.head in active
                and (not c.marker or c.marker.dependent in active)
                and (
                    self.dash is None
                    or c.arc.head not in self.virtual
                    or c.arc.head != self.root
                    or c.arc.head_reading in self.agreed
                )
            ]

    def choices(self, i, choices):
        if i in self.virtual and i != self.root:
            return [c for c in choices if c is not Anchor.ROOT]
        if self.dash is not None and i == self.root and not self.rebind:
            return [c for c in choices if c is Anchor.ROOT]
        return choices

    def link(self, domains, factors):
        users = defaultdict(lambda: defaultdict(set))
        for j in range(len(self.words)):
            for c in domains["head", j]:
                if (
                    isinstance(c, Attachment)
                    and c.arc.head in self.virtual
                    and c.arc.label not in {"case", "neg", "aux", "cc", "punct", "cop"}
                ):
                    users[c.arc.head][j].add(c)
        for i in sorted(self.virtual):
            a = self.parents.get(i)
            if a and a.label in {"case", "aux"}:
                # A function word is licensed only by its governor. Its
                # presence is rechecked by the case/auxiliary constraints.
                continue
            witness(domains, factors, i, users[i])

    def network(self):
        return compile_prefix(self.prefix, closed=True, projection=self)

    def propagate(self):
        if self.cached is None:
            compiled = self.network()
            self.cached = compiled, compiled.solve(self.engine)
        return self.cached

    def results(self, bounded):
        compiled, result = self.propagate()
        for state in bounded(result.enumerate()):
            r = compiled.reading(state)
            if len(r.roots) != 1 or not any(
                state["head", i] is not Anchor.ABSENT for i in self.virtual
            ):
                continue
            if any(f and f.correction for f in r.morphology):
                continue
            if not self.compatible(r):
                continue
            answer = self.compact(r)
            if answer:
                yield answer

    def compatible(self, r):
        (root,) = r.roots
        old = self.source
        for a in r.arcs:
            if a.rule == "quantity" and not any(
                all(r.morphology[i] == form for i, form in members)
                and any(
                    b.dependent == a.head
                    and b.rule in {"counted_object", "counted_subject"}
                    and role(r, a.head)[1] == case
                    for b in r.arcs
                )
                for members, case in self.count_support[a]
            ):
                return False
        if root in self.virtual and root != self.root:
            return False
        if not any(
            a.head == root and a.label in {"nsubj", "nsubj:pass"} for a in r.arcs
        ):
            form = r.morphology[root]
            if "Impe" not in form.grammemes and form.person not in {"1per", "2per"}:
                return False

        def core(tree):
            return Counter(
                role(tree, a.dependent)
                for a in tree.arcs
                if a.head in tree.roots
                and a.label
                not in {"advmod", "neg", "aux", "cop", "aux:pass", "punct", "discourse"}
            )

        if root in self.virtual:
            before, after = core(old), core(r)
            # Unmatched additions are legal when the core is preserved.
            # Overt case changes cannot silently replace a governed position.
            if before - after or any(
                k[0] in {"nsubj", "obj", "iobj"} for k in after - before
            ):
                return False
            if self.nominal and not any(
                a.head == root and a.label == "amod" for a in r.arcs
            ):
                return False
            if not before and not any(
                a.head == root and a.label == "advmod" for a in r.arcs
            ):
                return False
            if any(a.label == "neg" for a in old.arcs) and not any(
                a.label == "neg" for a in r.arcs
            ):
                return False
        # Compare every ancestor, including overt ones. Never substitute a
        # sibling with identical gender but another governor or preposition.
        parents = {a.dependent: a for a in r.arcs}
        for i in self.virtual:
            if not r.morphology[i] or i == root:
                continue
            if (
                r.morphology[i].number != old.morphology[i].number
                and not any(
                    a.head == i and a.label in {"amod", "nummod"} for a in r.arcs
                )
                and self.parents[i].label != "aux"
            ):
                return False
            src = dst = i
            while src in self.parents:
                if dst not in parents:
                    return False
                if role(old, src) != role(r, dst) and not (
                    root not in self.virtual
                    and self.parents[src].head == self.root
                    and parents[dst].head == root
                ):
                    return False
                src = self.parents[src].head
                dst = parents[dst].head
            if dst != root:
                return False
        return True

    def compact(self, r):
        (root,) = r.roots
        children = defaultdict(list)
        for a in r.arcs:
            children[a.head].append(a)

        # Topological insertion. Overt tokens keep their exact mutual order.
        def descendants(i):
            return (
                [i]
                if i not in self.virtual
                else [k for a in children[i] for k in descendants(a.dependent)]
            )

        left = defaultdict(list)
        right = defaultdict(list)

        def locate(i, parent=None):
            if i in self.virtual:
                if i == root:
                    subjects = [
                        j
                        for a in children[i]
                        if a.label.startswith("nsubj")
                        for j in descendants(a.dependent)
                    ]
                    pos = (
                        self.dash
                        if self.dash is not None
                        else max(subjects, default=len(self.virtual) - 1) + 1
                    )
                    negative = next(
                        (a.dependent for a in children[i] if a.label == "neg"), None
                    )
                    if negative is not None:
                        pos = negative + 1
                    if self.nominal:
                        pos = max(
                            (a.dependent + 1 for a in children[i] if a.label == "amod"),
                            default=pos,
                        )
                    left[pos].append(i)
                else:
                    anchors = descendants(i)
                    if not anchors:
                        if parent is None:
                            return
                        pos = parent
                        left[pos].insert(0, i)
                    elif any(
                        a.label in {"nmod", "appos", "flat", "conj"}
                        for a in children[i]
                    ):
                        pos = min(anchors)
                        left[pos].append(i)
                    else:
                        pos = max(anchors)
                        right[pos].append(i)
            else:
                pos = i
            for a in children[i]:
                locate(a.dependent, pos)

        locate(root)
        order = []
        for j in range(len(self.virtual), len(self.words) + 1):
            order.extend(left[j])
            if j < len(self.words):
                order.append(j)
            order.extend(right[j])
        if len(order) != len(r.arcs) + 1:
            return
        ids = {k: j for j, k in enumerate(order)}

        def translate(f):
            return (
                replace(f, auxiliary=ids[f.auxiliary]) if isinstance(f, Future) else f
            )

        forms = tuple(translate(r.morphology[j]) for j in order)
        edges = tuple(
            sorted(
                (
                    replace(
                        a,
                        head=ids[a.head],
                        dependent=ids[a.dependent],
                        head_reading=translate(a.head_reading),
                        dependent_reading=translate(a.dependent_reading),
                    )
                    for a in r.arcs
                ),
                key=lambda a: a.dependent,
            )
        )
        reading = Reading(forms, edges, (ids[root],), ())
        if not ordered(reading):
            return
        row = []
        for j in order:
            w = self.words[j]
            f = r.morphology[j]
            if j in self.virtual:
                w = replace(
                    w,
                    # A dependent with no agreement and no counterpart
                    # in the source cannot by itself license a copied head.
                    needs_confirmation=(
                        j != root
                        and bool(children[j])
                        and all(
                            a.label in {"nmod", "appos", "flat", "conj"}
                            and not any(
                                b.head == j and b.label == a.label
                                for b in self.source.arcs
                            )
                            for a in children[j]
                        )
                    ),
                    surface=self.surfaces[j][
                        f.infinitive if isinstance(f, Future) else f
                    ],
                )
            row.append(replace(w, domain=(f,)))
        return tuple(row), reading


def ordered(r):
    """Recheck deferred surface constraints on a single fixed assignment."""
    for a in r.arcs:
        charge("structure")
        if a.rule in {"short_predication", "nominal_predication"}:
            if a.label == "neg" and a.dependent + 1 != a.head:
                return False
            continue
        if a.rule in {
            "quantity",
            "analytic_future",
            "nominal_designation",
            "counted_object",
            "counted_subject",
        }:
            continue
        i, j = sorted((a.head, a.dependent))
        if a not in evaluate_pair(i, j, (r.morphology[i],), (r.morphology[j],)):
            return False
    options = _options(r.arcs, len(r.morphology))
    for a in r.arcs:
        if a.rule in {"counted_subject", "counted_object"}:
            options[a.dependent] = [
                Attachment(a, m)
                for m in r.arcs
                if m.head == a.dependent and m.label == "nummod"
            ]
    domains = {("head", j): tuple(v) for j, v in enumerate(options)}
    domains["head", r.roots[0]] = (Anchor.ROOT,)
    for i, choices in enumerate(options):
        if i != r.roots[0] and not choices:
            return False
        for factor in (
            *_case_constraints(i, choices, closed=True),
            *_nominal_group_constraints(i, choices),
        ):
            if not factor.supports(domains):
                return False
    return True
