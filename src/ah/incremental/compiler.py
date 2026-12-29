from collections import defaultdict, deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from enum import Enum, auto
from itertools import combinations, product

from .constraints import Domains, Factor, TableFactor, Value, Variable
from .incremental_solver import IncrementalSolver
from .morphology import Morph
from .prefix_pairs import Arc, PrefixPairs, finite
from .separators import Solution, solve


class Anchor(Enum):
    ROOT = auto()
    PENDING = auto()
    ABSENT = auto()


@dataclass(frozen=True, slots=True)
class Attachment:
    arc: Arc
    marker: Arc | None = None


type Head = Anchor | Attachment


@dataclass(frozen=True, slots=True)
class Reading:
    morphology: tuple[Morph, ...]
    arcs: tuple[Arc, ...]
    roots: tuple[int, ...]
    pending: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: str
    token: int | None


@dataclass(frozen=True, slots=True)
class Compiled:
    domains: Domains
    factors: tuple[Factor, ...]
    versions: tuple[int, ...]
    diagnostics: tuple[Diagnostic, ...]

    def solve(self, incremental: IncrementalSolver | None = None) -> Solution:
        backend = solve if incremental is None else incremental.solve
        return backend(self.domains, self.factors)

    def diagnose(self, solution: Solution) -> tuple[Diagnostic, ...]:
        if not solution.exists and not self.diagnostics:
            return (Diagnostic("NO_ALTERNATIVE", None),)
        return self.diagnostics

    def reading(self, assignment: Mapping[Variable, Value]) -> Reading:
        count = len(self.versions)
        heads = tuple(assignment["head", index] for index in range(count))
        return Reading(
            tuple(assignment["morph", index] for index in range(count)),
            tuple(head.arc for head in heads if isinstance(head, Attachment)),
            tuple(index for index, head in enumerate(heads) if head is Anchor.ROOT),
            tuple(index for index, head in enumerate(heads) if head is Anchor.PENDING),
        )


@dataclass(frozen=True, slots=True)
class _Constraint:
    scope: tuple[Variable, ...]
    allows: Callable[..., bool]
    parameters: tuple = ()

    @property
    def immutable_key(self) -> tuple:
        return self.allows, self.parameters

    def entailed(self, domains: Domains) -> bool:
        choices = domains[self.scope[0]]
        if self.allows in (_head_reading_agrees, _head_depth_agrees):
            return all(_head_index(c) != self.parameters[0] for c in choices)
        if self.allows is _different_slots:
            return any(
                all(_slot(c) != self.parameters[0] for c in domains[key])
                for key in self.scope
            )
        if self.allows in (_case_has_host, _host_has_case, _modifier_matches, _member_in_group):
            return self.parameters[0].isdisjoint(choices)
        return False

    def supports(self, domains: Domains) -> bool:
        return any(self.allows(*row, *self.parameters) for row in product(*(domains[key] for key in self.scope)))


def _requires_auxiliary(selected, choice, root, form):
    return selected != form or (
        isinstance(choice, Attachment) and choice.arc.label == "aux"
        and choice.arc.head == root and choice.arc.head_reading == form
    )


def _auxiliary_leaf(choice, parent, head):
    return (_head_index(choice) != head or not isinstance(parent, Attachment)
            or parent.arc.label != "aux")


def _head_index(value: Head) -> int | None:
    return value.arc.head if isinstance(value, Attachment) else None


def _slot(value: Head) -> tuple | None:
    if value is Anchor.ROOT:
        return ("root",)
    if isinstance(value, Attachment):
        arc = value.arc
        if arc.label in {"nsubj:pass", "csubj"}:
            return arc.head, "nsubj"
        if arc.label in {"nsubj", "obj", "iobj", "case", "aux"}:
            return arc.head, arc.label
    return None


def _has_depth(choice, depth):
    return isinstance(choice, Attachment) == (depth > 0)


def _head_reading_agrees(choice, form, head):
    return _head_index(choice) != head or choice.arc.head_reading == form


def _head_depth_agrees(choice, depth, parent_depth, head):
    return _head_index(choice) != head or depth == parent_depth + 1


def _different_slots(first, second, slot):
    return _slot(first) != slot or _slot(second) != slot


def _case_has_host(case, host, selected, closed):
    if case not in selected:
        return True
    if host is Anchor.ROOT and case.arc.rule == "predicate_case":
        return True
    if host is Anchor.PENDING:
        return not closed
    return isinstance(host, Attachment) and host.marker == case.arc


def _host_has_case(host, case, selected):
    return host not in selected or case == Attachment(host.marker)


def _modifier_matches(case, modifier, selected):
    return case not in selected or (
        isinstance(modifier, Attachment)
        and modifier.arc.label == "amod"
        and modifier.arc.head == case.arc.head
    )


def _member_in_group(choice, member, governed, dependent):
    if choice not in governed:
        return True
    return member_in_group(choice, member, dependent)


def member_in_group(choice, member, dependent):
    arc = choice.arc
    if arc.label == "appos":
        return isinstance(member, Attachment) and member.arc.label == "amod" and member.arc.head == dependent
    group_end = choice.marker.dependent - 1 if choice.marker else dependent
    return (
        isinstance(member, Attachment)
        and member.arc.label in {"nmod", "amod", "case"}
        and arc.head <= member.arc.head <= group_end
    )


def _options(arcs: tuple[Arc, ...], count: int, virtual=frozenset()) -> list[list[Attachment]]:
    markers = defaultdict(list)
    for arc in arcs:
        if arc.label in {"case", "nummod"}:
            markers[arc.head, arc.head_reading].append(arc)
    incoming = [[] for _ in range(count)]
    for arc in arcs:
        if arc.rule != "pp":
            incoming[arc.dependent].append(Attachment(arc))
            continue
        for marker in markers[arc.dependent, arc.dependent_reading]:
            if marker.label == "nummod" and arc.label != "obl":
                continue
            if marker.label=="nummod" and arc.label=="obl":
                numeral=marker.dependent_reading
                verb=arc.head_reading
                if "Impe" not in verb.grammemes and numeral.case in {"nomn",None} and verb.person in {"3per",None} and (verb.number=="plur" or verb.gender=="neut"):
                    incoming[arc.dependent].append(Attachment(replace(arc,label="nsubj",rule="counted_subject"),marker))
                if numeral.case in {"accs",None} and verb.transitivity=="tran":
                    incoming[arc.dependent].append(Attachment(replace(arc,label="obj",rule="counted_object"),marker))
                if numeral.case=="nomn":continue
            if arc.head == marker.dependent:
                continue
            if arc.label == "obl" or arc.head < marker.dependent or arc.head in virtual or marker.dependent in virtual:
                incoming[arc.dependent].append(Attachment(arc, marker))
    return incoming


def _depth_limits(incoming: list[list[Attachment]]) -> list[int]:
    count = len(incoming)
    remaining = []
    children = [[] for _ in incoming]
    limits = [0] * count
    for dependent, options in enumerate(incoming):
        parents = {choice.arc.head for choice in options}
        remaining.append(len(parents))
        for parent in parents:
            children[parent].append(dependent)
    ready = deque(index for index, parents in enumerate(remaining) if parents == 0)
    while ready:
        parent = ready.popleft()
        for child in children[parent]:
            limits[child] = max(limits[child], limits[parent] + 1)
            remaining[child] -= 1
            if remaining[child] == 0:
                ready.append(child)
    return [count - 1 if parents else limit for parents, limit in zip(remaining, limits)]


def _case_constraints(dependent: int, choices: tuple[Head, ...], *, closed: bool, intervals=True):
    dependent_key = ("head", dependent)
    by_nominal = defaultdict(set)
    by_marker = defaultdict(set)
    by_modifier = defaultdict(set)
    for choice in choices:
        if not isinstance(choice, Attachment):
            continue
        arc = choice.arc
        if arc.label in {"case", "nummod"}:
            by_nominal[arc.head].add(choice)
            for modifier in range(dependent + 1, arc.head) if intervals else ():
                by_modifier[modifier].add(choice)
        if choice.marker:
            by_marker[choice.marker.dependent].add(choice)
    for nominal, selected in by_nominal.items():
        yield _Constraint((dependent_key, ("head", nominal)), _case_has_host, (frozenset(selected), closed))
    for marker, selected in by_marker.items():
        yield _Constraint((dependent_key, ("head", marker)), _host_has_case, (frozenset(selected),))
    for modifier, selected in by_modifier.items():
        yield _Constraint((dependent_key, ("head", modifier)), _modifier_matches, (frozenset(selected),))


def _nominal_group_constraints(dependent: int, choices: tuple[Head, ...]):
    intervening = defaultdict(set)
    for choice in choices:
        if not isinstance(choice, Attachment) or choice.arc.label not in {"nmod","appos"}:
            continue
        arc = choice.arc
        group_end = choice.marker.dependent - 1 if choice.marker else dependent
        for index in range(arc.head + 1, group_end + 1):
            if index != dependent:
                intervening[index].add(choice)
    for index, governed in intervening.items():
        yield _Constraint(
            (("head", dependent), ("head", index)), _member_in_group, (frozenset(governed), dependent),
        )


def _root_paths(morphology, incoming, extra_roots=()):
    children = defaultdict(set)
    for choices in incoming:
        for choice in choices:
            arc = choice.arc
            children[arc.head, arc.head_reading].add((arc.dependent, arc.dependent_reading))
    frontier = {(i, f) for i, forms in enumerate(morphology) for f in forms if finite(f)}
    frontier.update(extra_roots)
    depths = [set() for _ in morphology]
    for depth in range(len(morphology)):
        if not frontier:
            break
        next_level = set()
        for node in frontier:
            depths[node[0]].add(depth)
            next_level.update(children.get(node, ()))
        frontier = next_level
    return tuple(tuple(sorted(values)) for values in depths)


def compile_prefix(prefix: PrefixPairs, *, closed: bool = False, projection=None) -> Compiled:
    from .analytic import analytic_domains
    originals = prefix.domains
    morphology, arcs = analytic_domains(prefix)
    from .dependencies import designations
    arcs = (*arcs, *designations(prefix.tokens, morphology))
    count = len(morphology)
    domains = {}
    factors = []
    diagnostics = []
    if closed and not count:
        return Compiled({("source", 0): ()}, (), (), (Diagnostic("NO_DATA", None),))

    virtual = projection.virtual if projection else frozenset()
    if projection:
        arcs = projection.edges(morphology, arcs)
    incoming = _options(arcs, count, virtual)
    if projection:
        projection.constrain(incoming)
    extra = projection.predicates if projection else frozenset()
    depths = _root_paths(morphology, incoming, extra) if closed else tuple(
        tuple(range(limit + 1)) for limit in _depth_limits(incoming)
    )
    slots = defaultdict(set)
    auxiliary_sites = {a.dependent for a in arcs if a.label == "aux"}
    for index, forms in enumerate(morphology):
        morph_key, head_key, depth_key = ("morph", index), ("head", index), ("depth", index)
        domains[morph_key] = forms
        choices = [*incoming[index]]
        if any(finite(form) or (index,form) in extra for form in forms):
            choices.append(Anchor.ROOT)
        if not closed:
            choices.append(Anchor.PENDING)
        if index in virtual:
            choices.append(Anchor.ABSENT)
            domains[morph_key] = (*forms, None)
        if projection:
            choices = projection.choices(index, choices)
        domain = domains[head_key] = tuple(choices)
        domains[depth_key] = tuple(sorted({0,*depths[index]})) if index in virtual else depths[index]

        if not forms:
            diagnostics.append(Diagnostic("NO_DATA", index))
        elif not any(
            "NUMB" in form.grammemes
            or (form.pos == "PRCL" and form.lemma == "не")
            or form.pos in {"NOUN", "NPRO", "VERB", "ADJF", "ADVB", "COMP", "PREP", "NUMR"}
            for form in forms
        ):
            diagnostics.append(Diagnostic("SCOPE_NOT_COVERED", index))
        elif not domain:
            diagnostics.append(Diagnostic("NO_ALTERNATIVE", index))
        elif domain == (Anchor.PENDING,):
            diagnostics.append(Diagnostic("PENDING_CONTROL", index))

        rows = []
        heads = set()
        for choice in domain:
            if isinstance(choice, Attachment):
                rows.append((choice, choice.arc.dependent_reading))
                heads.add(choice.arc.head)
            elif choice is Anchor.ABSENT:
                rows.append((choice,None))
            else:
                rows.extend((choice, form) for form in forms
                            if choice is Anchor.PENDING or finite(form) or (index,form) in extra)
            if (slot := _slot(choice)) is not None:
                slots[slot].add(index)
        factors.append(TableFactor((head_key, morph_key), rows))
        factors.append(_Constraint((head_key, depth_key), _has_depth))
        for head in sorted(heads):
            if head in auxiliary_sites:
                factors.append(_Constraint(
                    (head_key, ("head", head)), _auxiliary_leaf, (head,),
                ))
            factors.append(_Constraint(
                (head_key, ("morph", head)),
                _head_reading_agrees, (head,),
            ))
            factors.append(_Constraint(
                (head_key, depth_key, ("depth", head)),
                _head_depth_agrees, (head,),
            ))
        # Virtual positions have no surface order until their hosts are known.
        # Apply the same interval constraints after compacting the selected tree.
        if not virtual:
            factors.extend(_case_constraints(index, domain, closed=closed))
            factors.extend(_nominal_group_constraints(index, domain))
        else:
            factors.extend(_case_constraints(index,domain,closed=closed,intervals=False))

    for root, forms in enumerate(morphology):
        for form in forms[len(originals[root]):]:
            factors.append(_Constraint(
                (("morph", root), ("head", form.auxiliary)), _requires_auxiliary, (root, form),
            ))
    if closed:
        forced_roots = [i for i in range(count) if domains["head", i] == (Anchor.ROOT,)]
        if len(forced_roots) > 1:
            diagnostics.extend(Diagnostic("RULE_GAP", i) for i in forced_roots)

    for slot, candidates in slots.items():
        for left, right in combinations(sorted(candidates), 2):
            factors.append(_Constraint(
                (("head", left), ("head", right)),
                _different_slots, (slot,),
            ))
    if projection:
        projection.link(domains, factors)
    return Compiled(domains, tuple(factors), prefix.versions, tuple(diagnostics))
