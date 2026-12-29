"""Predicative links are conditional on their head being the clause root.

Keep them separate from ordinary dependencies: a noun governed by a verb
cannot acquire a subject just because it has a nominative reading.
"""

from dataclasses import replace
from itertools import product

from ah.russian_grammar.predication import INSTRUMENTAL_COPULAS, _copula_agrees
from ah.russian_grammar.prepositions import DASHES

from .prefix_pairs import NOMINAL, PROPER_NAME, Arc, finite

SHORT = {"ADJS", "PRTS"}
LINKS = INSTRUMENTAL_COPULAS | {"быть", "стать", "становиться", "являться"}


def agrees(subject, predicate):
    return (
        not subject.number or not predicate.number or subject.number == predicate.number
    ) and (
        subject.number == "plur"
        or not predicate.gender
        or not subject.gender
        or subject.gender == predicate.gender
    )


def predicative_link(h, d, head, dep):
    if head.correction or dep.correction:
        return
    if head.pos == "INFN" and d < h:
        if dep.pos == "INFN":
            return Arc(h, d, "csubj", head, dep, "infinitival_predication")
        if dep.pos in NOMINAL and dep.case == "nomn":
            return Arc(h, d, "nsubj", head, dep, "infinitival_predication")
    if dep.pos == "INFN" and (
        head.pos == "PRED"
        or "Prdx" in head.grammemes
        or head.pos == "NOUN"
        and head.case == "nomn"
        and d < h
    ):
        return Arc(h, d, "csubj", head, dep, "infinitive_subject")
    if dep.pos not in NOMINAL or (dep.case != "nomn" and not dep.open_nominal):
        return
    if head.pos == "ADVB":
        from .grammar import adjunct_role, ActantRole

        if adjunct_role(head) == ActantRole.LOCATION:
            return Arc(h, d, "nsubj", head, dep, "locative_predication")
    if head.pos in SHORT and agrees(dep, head):
        if head.pos == "PRTS" and head.voice != "pssv":
            return
        return Arc(
            h,
            d,
            "nsubj:pass" if head.pos == "PRTS" else "nsubj",
            head,
            dep,
            "short_predication",
        )
    if head.pos == "NOUN" and head.case in {"nomn", "ablt"}:
        return Arc(h, d, "nsubj", head, dep, "nominal_predication")
    if (
        head.pos == "ADJF"
        and head.case in {"nomn", "ablt"}
        and "Apro" not in head.grammemes
        and agrees(dep, head)
    ):
        return Arc(h, d, "nsubj", head, dep, "adjectival_predication")


def pair_links(left, right, first, second):
    for a, b in product(first, second):
        for h, d, x, y in ((left, right, a, b), (right, left, b, a)):
            link = predicative_link(h, d, x, y)
            if link:
                yield link


def state(form, forms):
    # Prdx licenses predicative use. Homography with a short adjective
    # alone is insufficient ("быстро", "ровно", ...).
    return form.pos == "PRED" or (
        "Prdx" in form.grammemes
        and not any(g.pos == "PRED" and not g.correction for g in forms)
    )


def centres(prefix):
    """Return each candidate with the positions required inside its clause."""
    for i, forms in enumerate(prefix.domains):
        if any(
            not f.correction and (finite(f) or f.pos in SHORT or state(f, forms))
            for f in forms
        ):
            yield i, i
    for subject, _ in prepositional_links(prefix):
        # A noun followed by a PP can be one conjunct ("... и войны
        # в небесах"). Do not use it as the sole evidence of a split.
        # Leave unmarked noun groups to the structure choice.
        if subject.dependent_reading.pos == "NPRO" or any(
            t.surface in DASHES
            for t in prefix.tokens[subject.dependent + 1 : subject.head]
        ):
            yield subject.head, subject.dependent
    for a in prefix.predications:
        if (
            a.head_reading.case == "nomn"
            or a.rule in {"locative_predication", "infinitival_predication"}
        ) and a.head > a.dependent:
            yield a.head, a.dependent


def prepositional_links(prefix):
    # The governed noun follows both its subject and the preposition.
    # An append can only complete new triples at a new right endpoint.
    domains = prefix.domains
    cache = prefix.governed_links
    for head in range(len(cache), len(domains)):
        cache.append(tuple(_governed_links(prefix, domains, head)))
    return (pair for row in cache for pair in row)


def _governed_links(prefix, domains, head):
    if not any(f.pos == "NOUN" for f in domains[head]):
        return
    cases = (
        a
        for j in range(1, head)
        for a in prefix._pairs.get((j, head), ())
        if a.label == "case" and a.head == head and a.head_reading.pos == "NOUN"
    )
    for case in cases:
        for i in range(case.dependent):
            for f in domains[i]:
                if f.pos not in NOMINAL or f.case != "nomn" or f.correction or f.opaque:
                    continue
                yield (
                    Arc(
                        case.head,
                        i,
                        "nsubj",
                        case.head_reading,
                        f,
                        "prepositional_predication",
                    ),
                    replace(case, rule="predicate_case"),
                )


def state_edges(prefix, root, form):
    for i, domain in enumerate(prefix.domains):
        if i == root:
            continue
        for f in domain:
            if f.correction:
                continue
            if f.pos in NOMINAL and f.case == "datv" and "Af-p" not in f.grammemes:
                yield Arc(root, i, "obl", form, f, "state_dative")
            if f.pos in NOMINAL and f.case:
                yield Arc(root, i, "obl", form, f, "pp")


class Centre:
    """Constrain the existing dependency solver to one predicate and its subject."""

    virtual = frozenset()

    def __init__(self, prefix, root, form, subject, copula, markers):
        self.root = root
        self.predicates = {(root, form)}
        self.subject = subject
        self.fixed = {}
        self.extra = []
        self.markers = markers
        if subject:
            self.fixed[subject.dependent] = subject
            for h, inf in (
                (root, form),
                (subject.dependent, subject.dependent_reading),
            ):
                if inf.pos != "INFN" or inf.transitivity != "tran":
                    continue
                for i, domain in enumerate(prefix.domains):
                    if i in (root, subject.dependent) or any(
                        min(i, h) < m < max(i, h) for m in markers
                    ):
                        continue
                    for f in domain:
                        if (
                            f.pos in NOMINAL
                            and f.case in {"accs", "acc2"}
                            and not f.correction
                        ):
                            self.extra.append(
                                Arc(h, i, "obj", inf, f, "infinitive_object")
                            )
        else:
            self.extra.extend(state_edges(prefix, root, form))
        if copula:
            i, f = copula
            self.fixed[i] = Arc(
                root,
                i,
                "aux:pass" if form.pos == "PRTS" else "cop",
                form,
                f,
                "auxiliary",
            )
        for i in markers:
            f = next(
                (v for v in prefix.domains[i] if v.pos == "PRCL" and v.lemma == "это"),
                prefix.domains[i][0],
            )
            self.fixed[i] = Arc(root, i, "cop", form, f, "nominal_link")
        for i, domain in enumerate(prefix.domains):
            if i == root or i in self.fixed:
                continue
            for f in domain:
                if f.correction:
                    continue
                if (
                    f.pos == "PRCL"
                    and f.lemma == "не"
                    and i + 1 in {root, copula[0] if copula else root}
                ):
                    self.extra.append(
                        Arc(root, i, "neg", form, f, "predicate_negation")
                    )
                if form.pos in SHORT and f.pos in NOMINAL and f.case == "ablt":
                    self.extra.append(Arc(root, i, "obl", form, f, "short_predication"))
                if form.pos in SHORT | {"ADJF"} and f.pos == "ADVB":
                    self.extra.append(Arc(root, i, "advmod", form, f, "adverbial"))

    def edges(self, forms, arcs):
        return (
            *[
                a
                for a in arcs
                if a.label
                in {"nmod", "amod", "case", "flat", "nummod", "compound", "appos"}
                and a.dependent not in self.fixed
                and a.dependent != self.root
                and not (
                    self.subject
                    and a.head == self.root
                    and a.label == "amod"
                    and a.dependent < self.subject.dependent < self.root
                )
                and not any(
                    min(a.head, a.dependent) < m < max(a.head, a.dependent)
                    for m in self.markers
                )
            ],
            *self.fixed.values(),
            *self.extra,
        )

    def choices(self, i, choices):
        from .compiler import Anchor, Attachment

        if i == self.root:
            return [Anchor.ROOT]
        return [c for c in choices if isinstance(c, Attachment)]

    def constrain(self, incoming):
        # Drop impossible dependents before computing reachability.
        incoming[self.root].clear()
        for i, a in self.fixed.items():
            incoming[i][:] = [c for c in incoming[i] if c.arc == a]

    def link(self, domains, factors):
        for i, form in self.predicates:
            domains["morph", i] = (form,)


def models(prefix):
    domains = prefix.domains
    if not domains:
        return
    markers = tuple(
        i
        for i, t in enumerate(prefix.tokens)
        if t.surface in DASHES
        or any(f.pos == "PRCL" and f.lemma == "это" for f in domains[i])
    )
    if sum(prefix.tokens[i].surface in DASHES for i in markers) > 1:
        return
    if len(markers) > 2 or any(i == 0 or i == len(domains) - 1 for i in markers):
        return
    copulas = [
        (i, f)
        for i, forms in enumerate(domains)
        for f in forms
        if finite(f) and not f.correction and f.lemma in LINKS
    ]
    if any(
        forms and all(finite(f) and f.lemma not in LINKS for f in forms)
        for forms in domains
    ):
        return
    for subject, case in prepositional_links(prefix):
        if not all(subject.dependent < m < case.dependent for m in markers):
            continue
        model = Centre(prefix, case.head, case.head_reading, subject, None, markers)
        model.fixed[case.dependent] = case
        yield model
    for a in prefix.predications:
        if (
            a.dependent_reading.open_nominal
            and not markers
            and not copulas
            and a.head_reading.pos not in SHORT
        ):
            continue
        root, subject = a.head, a.dependent
        # A fixed abbreviation homonymous with a governing preposition
        # needs independent evidence before it can license a zero copula.
        if (
            not markers
            and not copulas
            and a.dependent_reading.opaque
            and any(
                edge.label == "case" and edge.dependent == subject and edge.head < root
                for edge in prefix.arcs
            )
        ):
            continue
        form = a.head_reading
        if a.rule == "infinitival_predication":
            if not any(prefix.tokens[i].surface in DASHES for i in markers):
                continue
        elif a.label == "csubj" and (
            form.pos == "NOUN"
            and not markers
            or form.pos != "NOUN"
            and not state(form, domains[root])
        ):
            continue
        if markers and not all(subject < m < root for m in markers):
            continue
        for copula in [None, *copulas]:
            if copula:
                if form.pos == "INFN":
                    continue
                if copula[0] in {root, subject} or not _copula_agrees(
                    copula[1], None if a.label == "csubj" else a.dependent_reading
                ):
                    continue
                if copula[1].lemma != "быть" and form.case != "ablt":
                    continue
            elif form.case == "ablt" or (
                root < subject and form.pos not in SHORT and a.label != "csubj"
            ):
                continue
            if (
                not markers
                and not copula
                and form.grammemes & PROPER_NAME
                and a.dependent_reading.grammemes & PROPER_NAME
            ):
                continue
            yield Centre(prefix, root, form, a, copula, markers)
    if not markers:
        for i, forms in enumerate(domains):
            for f in forms:
                if not state(f, forms) or f.correction:
                    continue
                for copula in [None, *copulas]:
                    if copula and (
                        copula[0] == i
                        or not _copula_agrees(copula[1], None)
                        or copula[1].lemma not in {"быть", "стать", "становиться"}
                    ):
                        continue
                    if not copula and len(domains) == 1 and f.pos != "PRED":
                        continue
                    yield Centre(prefix, i, f, None, copula, ())


def _structures(prefix):
    from .compiler import compile_prefix
    from .costs import charge

    if any(
        t.surface in {",", ":", ";"} or not d or all(f.pos == "CONJ" for f in d)
        for t, d in zip(prefix.tokens, prefix.domains, strict=True)
    ):
        return
    for model in models(prefix):
        charge("structure")
        compiled = compile_prefix(prefix, closed=True, projection=model)
        if prefix.centre_solver is None:
            from .incremental_solver import IncrementalSolver

            prefix.centre_solver = IncrementalSolver()
        solution = compiled.solve(prefix.centre_solver)
        if solution.exists:
            yield model, compiled, solution


def structures(prefix):
    # Cache only a completed search. If the solver raises, no partial
    # list can license a reading on retry.
    if prefix.centre_proofs is None:
        prefix.centre_proofs = tuple(_structures(prefix))
    yield from prefix.centre_proofs


def explicit_nominal(prefix):
    """Only unambiguous nominatives can preempt a parallel object reading."""
    for model, _, solution in structures(prefix):
        link = model.subject
        if not link or link.rule != "nominal_predication" or solution.count != 1:
            continue
        if all(
            f.pos in NOMINAL and f.case == "nomn"
            for i in (link.head, link.dependent)
            for f in prefix.domains[i]
            if not f.correction
        ):
            return True
    return False


def narrow_overlapping(prefix, rows, narrow):
    """Project one real choice at a time and propagate it in each original CSP.

    Independent unions of several columns would admit combinations that
    never coexisted in any model. Recompute support after every restriction.
    """
    from .compiler import Compiled
    from .probes import restrict, sites

    while len(rows) > 1:
        support = {}
        for _, _, result in rows:
            for k, values in result.supports().items():
                if k[0] in {"head", "morph"}:
                    support.setdefault(k, set()).update(values)
        candidates = sites(prefix.tokens, support)
        site = min(candidates, key=lambda x: (x[0], len(x[-1])), default=None)
        if not site:
            return
        k = site[1]
        compiled = Compiled({k: tuple(support[k])}, (), prefix.versions, ())
        selected = narrow(prefix.tokens, compiled, compiled.solve())
        values = selected.supports().get(k, ())
        if not values or len(values) >= len(support[k]):
            return
        kept = []
        for model, c, r in rows:
            previous = r.supports()[k]
            if not previous.intersection(values):
                continue
            if not previous.issubset(values):
                c = restrict(c, k, values)
                r = c.solve()
            if r.exists:
                kept.append((model, c, r))
        rows = kept
    return next(iter(rows), None)


def select_centre(prefix, rows, narrow):
    """Expose only differences fixed within each complete model.

    The model variable keeps the choices correlated. Internal attachment
    ambiguity is resolved on the selected model's original factors.
    """
    from .compiler import Compiled
    from .constraints import TableFactor

    if not rows or len(rows) == 1:
        return next(iter(rows), None)
    if not narrow:
        return
    supports = [s.supports() for _, _, s in rows]
    key = ("centre", 0)
    domains = {key: tuple(range(len(rows)))}
    factors = []
    for i in range(len(prefix.tokens)):
        for kind in ("morph", "head"):
            k = kind, i
            if any(len(s[k]) != 1 for s in supports):
                # This column varies inside a model. Keep its original
                # constraints there, and select on fixed columns first.
                continue
            values = tuple(next(iter(s[k])) for s in supports)
            domains[k] = tuple(dict.fromkeys(values))
            factors.append(TableFactor((key, k), enumerate(values)))
    compiled = Compiled(domains, tuple(factors), prefix.versions, ())
    selected = narrow(prefix.tokens, compiled, compiled.solve())
    remaining = selected.supports()
    if selected.count == 1:
        return rows[next(iter(remaining[key]))]
    from .probes import sites

    # A refused probe must never trigger the same question on another view.
    if selected.exists and not next(sites(prefix.tokens, remaining), None):
        return narrow_overlapping(
            prefix, [rows[i] for i in sorted(remaining[key])], narrow
        )


def complete_centre(prefix, narrow=None):
    row = select_centre(prefix, tuple(structures(prefix)), narrow)
    if not row:
        return
    model, compiled, solution = row
    if solution.count > 1 and narrow:
        solution = narrow(prefix.tokens, compiled, solution)
    if solution.count != 1:
        return
    reading = compiled.reading(
        {k: next(iter(v)) for k, v in solution.supports().items()}
    )
    return replace(
        reading,
        arcs=tuple(
            a
            for a in reading.arcs
            if a.dependent not in model.markers or a.dependent_reading.pos == "PRCL"
        ),
    )


def simple_centre(prefix, narrow, choose, function, ordinary):
    from .scopes import Scope, nominal_assertion

    if ordinary and not any(
        finite(f) and f.lemma in LINKS for d in prefix.domains for f in d
    ):
        return
    supported = tuple(structures(prefix))
    if not supported:
        return
    if function != "ASSERTION" and all(
        not model.markers
        and all(
            a.rule == "predicate_case"
            or a.rule in {"nominal_predication", "prepositional_predication"}
            and a.dependent_reading.pos == "NOUN"
            for a in model.fixed.values()
        )
        and model.fixed
        and not any(a.label == "neg" for a in model.extra)
        for model, _, _ in supported
    ):
        if nominal_assertion(choose, len(prefix.tokens) - 1) != 0:
            return

    reading = complete_centre(prefix, narrow)
    if not reading:
        return
    root = reading.roots[0]
    form = reading.morphology[root]
    if (
        form.pos == "PRTS"
        and any(a.label in {"nmod", "amod", "appos", "flat"} for a in reading.arcs)
        and any(a.label == "obl" for a in reading.arcs)
    ):
        # The forest distinguishes an agent from a bare instrumental.
        return
    markers = tuple(
        i
        for i, t in enumerate(prefix.tokens)
        if t.surface in DASHES
        or reading.morphology[i].pos == "PRCL"
        and reading.morphology[i].lemma == "это"
    )
    if form.pos == "NOUN" and not any(a.label == "cop" for a in reading.arcs):
        if markers and any(a.label in {"nmod", "appos"} for a in reading.arcs):
            return
    return reading, Scope("ATOM", markers, (root,))
