from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum, auto
from itertools import combinations, product

from .constraints import Domains, Factor, TableFactor, Value, Variable
from .morphology import Morph
from .prefix_pairs import Arc, PrefixPairs, finite
from .separators import Solution, solve


class Anchor(Enum):
    ROOT = auto()
    PENDING = auto()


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

    def solve(self) -> Solution:
        return solve(self.domains, self.factors)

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

    def supports(self, domains: Domains) -> bool:
        return any(self.allows(*row) for row in product(*(domains[key] for key in self.scope)))


def _head_index(value: Head) -> int | None:
    return value.arc.head if isinstance(value, Attachment) else None


def _slot(value: Head) -> tuple | None:
    if value is Anchor.ROOT:
        return ("root",)
    if isinstance(value, Attachment):
        arc = value.arc
        if arc.label in {"nsubj", "obj", "iobj", "case"}:
            return arc.head, arc.label
        if arc.rule == "bare_government":
            return arc.head, arc.rule, arc.dependent_reading.case
    return None


def _options(arcs: tuple[Arc, ...], count: int) -> list[list[Attachment]]:
    markers = defaultdict(list)
    for arc in arcs:
        if arc.label == "case":
            markers[arc.head, arc.head_reading].append(arc)
    incoming = [[] for _ in range(count)]
    for arc in arcs:
        if arc.rule != "pp":
            incoming[arc.dependent].append(Attachment(arc))
            continue
        for marker in markers[arc.dependent, arc.dependent_reading]:
            if arc.head == marker.dependent:
                continue
            if arc.label == "obl" or arc.head < marker.dependent:
                incoming[arc.dependent].append(Attachment(arc, marker))
    return incoming


def _case_constraints(dependent: int, choices: tuple[Head, ...], *, closed: bool):
    dependent_key = ("head", dependent)
    by_nominal = defaultdict(set)
    by_marker = defaultdict(set)
    by_modifier = defaultdict(set)
    for choice in choices:
        if not isinstance(choice, Attachment):
            continue
        arc = choice.arc
        if arc.label == "case":
            by_nominal[arc.head].add(choice)
            for modifier in range(dependent + 1, arc.head):
                by_modifier[modifier].add(choice)
        if choice.marker:
            by_marker[choice.marker.dependent].add(choice)
    for nominal, selected in by_nominal.items():
        def case_has_host(case, host, selected=frozenset(selected)):
            if case not in selected:
                return True
            if host is Anchor.PENDING:
                return not closed
            return isinstance(host, Attachment) and host.marker == case.arc

        yield _Constraint((dependent_key, ("head", nominal)), case_has_host)
    for marker, selected in by_marker.items():
        def host_has_case(host, case, selected=frozenset(selected)):
            return host not in selected or case == Attachment(host.marker)

        yield _Constraint((dependent_key, ("head", marker)), host_has_case)
    for modifier, selected in by_modifier.items():
        def modifier_matches(case, modifier, selected=frozenset(selected)):
            return case not in selected or (
                isinstance(modifier, Attachment)
                and modifier.arc.label == "amod"
                and modifier.arc.head == case.arc.head
            )

        yield _Constraint((dependent_key, ("head", modifier)), modifier_matches)


def _nominal_group_constraints(dependent: int, choices: tuple[Head, ...]):
    intervening = defaultdict(set)
    for choice in choices:
        if not isinstance(choice, Attachment) or choice.arc.label != "nmod":
            continue
        arc = choice.arc
        group_end = choice.marker.dependent - 1 if choice.marker else dependent
        for index in range(arc.head + 1, group_end + 1):
            if index != dependent:
                intervening[index].add(choice)
    for index, choices in intervening.items():
        def in_group(choice, member, governed=frozenset(choices)):
            if choice not in governed:
                return True
            arc = choice.arc
            group_end = choice.marker.dependent - 1 if choice.marker else dependent
            return (
                isinstance(member, Attachment)
                and member.arc.label in {"nmod", "amod", "case"}
                and arc.head <= member.arc.head <= group_end
            )

        yield _Constraint((("head", dependent), ("head", index)), in_group)


def compile_prefix(prefix: PrefixPairs, *, closed: bool = False) -> Compiled:
    morphology = prefix.domains
    count = len(morphology)
    domains = {}
    factors = []
    diagnostics = []
    if closed and not count:
        return Compiled({("source", 0): ()}, (), (), (Diagnostic("NO_DATA", None),))

    incoming = _options(prefix.arcs, count)
    slots = defaultdict(set)
    for index, forms in enumerate(morphology):
        morph_key, head_key, depth_key = ("morph", index), ("head", index), ("depth", index)
        domains[morph_key] = forms
        choices = [*incoming[index]]
        if any(finite(form) for form in forms):
            choices.append(Anchor.ROOT)
        if not closed:
            choices.append(Anchor.PENDING)
        domain = domains[head_key] = tuple(choices)
        domains[depth_key] = tuple(range(count))

        if not forms:
            diagnostics.append(Diagnostic("NO_DATA", index))
        elif not any(form.pos in {"NOUN", "NPRO", "VERB", "ADJF", "ADVB", "PREP"} for form in forms):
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
            else:
                rows.extend((choice, form) for form in forms
                            if choice is Anchor.PENDING or finite(form))
            if (slot := _slot(choice)) is not None:
                slots[slot].add(index)
        factors.append(TableFactor((head_key, morph_key), rows))
        factors.append(_Constraint(
            (head_key, depth_key), lambda choice, depth: isinstance(choice, Attachment) == (depth > 0),
        ))
        for head in sorted(heads):
            factors.append(_Constraint(
                (head_key, ("morph", head)),
                lambda choice, form, head=head: _head_index(choice) != head or choice.arc.head_reading == form,
            ))
            factors.append(_Constraint(
                (head_key, depth_key, ("depth", head)),
                lambda choice, depth, parent_depth, head=head:
                    _head_index(choice) != head or depth == parent_depth + 1,
            ))
        factors.extend(_case_constraints(index, domain, closed=closed))
        factors.extend(_nominal_group_constraints(index, domain))

    for slot, candidates in slots.items():
        for left, right in combinations(sorted(candidates), 2):
            factors.append(_Constraint(
                (("head", left), ("head", right)),
                lambda first, second, slot=slot: _slot(first) != slot or _slot(second) != slot,
            ))
    return Compiled(domains, tuple(factors), prefix.versions, tuple(diagnostics))
