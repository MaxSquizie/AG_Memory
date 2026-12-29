from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from ah.russian_grammar.parser import AnalysisBudgetExceeded, Occurrence
from ah.russian_grammar.prepositions import DASHES

if TYPE_CHECKING:
    from .driver import Step
    from .groups import Region

from .compiler import Reading
from .diagnostics import issue
from .grammar import CONTRAST, supports_dependency
from .prefix_pairs import finite
from .probe_templates import Axis
from .probes import ask
from .scopes import Scope


@dataclass(frozen=True, slots=True)
class Transfer:
    position: int
    left: int
    right: int


@dataclass(frozen=True, slots=True)
class Recovery:
    antecedent: tuple[str, int, int]
    fragments: tuple[tuple[str, int, int], ...]
    tokens: tuple[Occurrence, ...]
    reading: Reading
    scope: Scope | None = None
    inherited: tuple[int, ...] = ()
    regions: tuple = ()
    conditional: tuple[Transfer, ...] = ()
    previous_clause: bool = False


@dataclass(frozen=True, slots=True)
class Parallel:
    ordinary: bool


@dataclass(frozen=True, slots=True)
class Distribution:
    reading: Reading
    series: "Region"


@dataclass(frozen=True, slots=True)
class History:
    load: Callable[[], Iterable["Step"]]
    allow_nominal: bool


def advance_recovery(prefix, source):
    """Update the open lattice without selecting or admitting a reading."""
    from .gap_alignment import project

    return len(prefix.tokens) >= 4 and project(prefix, source)


def transfer_choice(choose, left, right, word, labels):
    options = tuple(
        f"Restore {label}: {word}" if label else "No transfer" for label in labels
    )
    return choose(left, right, "ellipsis", Axis.RESTORATION, options)


def resolve_recovery(
    prefix, decision, turn, text, selector, request: Parallel | Distribution | History
):
    """One admission point. A miss may resume parsing, a failed proof may not."""
    from .frontier import grammar_choice
    from .gap_alignment import project
    from .parallel import distribute_series

    if (
        decision.recovery_rejected
        or decision.recovery
        or any(i.code == "COMPUTATION_LIMIT" for i in decision.issues)
    ):
        return decision
    source = decision.source
    probes = list(decision.probes)
    issues = []
    choose = grammar_choice(selector, source, prefix.tokens, text, probes, issues)

    def report(code, *grounds, defer=False):
        issues.append(issue(code, source, *grounds, terminal=True, defer=defer))

    try:
        if isinstance(request, Parallel):
            candidate = project(
                prefix, source, choose, report, ordinary=request.ordinary
            )
        elif isinstance(request, Distribution):
            candidate = distribute_series(
                prefix, source, request.reading, request.series
            )
            if candidate is None:
                report("SCOPE_NOT_COVERED", "distributed series", defer=True)
        elif isinstance(request, History):
            if decision.complete and not (
                request.allow_nominal
                and decision.admissible
                and decision.reading
                and any(a.rule == "nominal_predication" for a in decision.reading.arcs)
            ):
                return decision
            if probes or any(i.code == "NO_FRAME" for i in decision.issues):
                return decision
            candidate = _from_history(
                prefix, decision, turn, text, request.load, selector, probes
            )
            if not isinstance(candidate, Recovery):
                return candidate
        else:
            raise TypeError(request)

        if not candidate and not issues:
            if len(probes) == len(decision.probes):
                return None
            report("NO_ALTERNATIVE", "incomplete alignment")
        if candidate and not issues:
            for transfer in candidate.conditional:
                j = transfer.position
                origin, a, b = candidate.fragments[j]
                relation = next(
                    (arc.label for arc in candidate.reading.arcs if arc.dependent == j),
                    "root",
                )
                word = f"{candidate.tokens[j].surface} [{origin}:{a},{b})"
                answer = transfer_choice(
                    choose, transfer.left, transfer.right, word, (relation, None)
                )
                if answer != 0:
                    if not issues:
                        report("NO_ALTERNATIVE", "unlicensed transfer")
                    break
        if not issues:
            result = _admit(
                prefix, decision, text, selector, candidate, probes, choose, issues
            )
            if result.admissible:
                return result
            return replace(result, recovery=None, recovery_rejected=True)
    except AnalysisBudgetExceeded as exc:
        report("COMPUTATION_LIMIT", str(exc))
    return replace(
        decision,
        recovery_rejected=True,
        complete=False,
        reading=None,
        scope=None,
        issues=tuple(issues),
        probes=tuple(probes),
    )


def _from_history(prefix, decision, turn, text, load, selector, probes):
    tokens = prefix.tokens
    start = int(
        any(
            f.pos == "CONJ" and f.lemma in CONTRAST and not f.correction
            for f in prefix.domains[0]
        )
    )
    if len(tokens) < start + 2:
        return decision
    marked = any(t.surface in DASHES for t in tokens[start:])
    if not marked and not (turn.reply_to or start):
        return decision
    if any(finite(f) for domain in prefix.domains for f in domain) and not (
        start or turn.reply_to
    ):
        return decision
    candidates = []
    uncertain = []
    from .gap_alignment import continuations

    for step in load():
        d = step.decision
        if (
            not step.boundary
            or not d.admissible
            or not d.reading
            or step.discourse_scope != turn.scope
        ):
            continue
        if turn.reply_to and d.source[0] != turn.reply_to:
            continue
        controlled = (
            d.scope is not None
            and d.scope.tree is not None
            and any(a.rule == "controlled_infinitive" for a in d.reading.arcs)
        )
        composite = controlled or (d.scope is not None and len(d.reading.roots) > 1)
        for root in d.reading.roots[:1] if composite else d.reading.roots:
            verb = step.tokens[root]
            label = f"{verb.surface} [{d.source[0]}:{verb.start},{verb.end})"
            if not composite and (
                (d.scope and d.scope.operator != "ATOM") or len(d.reading.roots) != 1
            ):
                uncertain.append(label)
                continue
            rows = list(
                dict.fromkeys(continuations(step, prefix, decision.source, start))
            )
            if len(rows) == 1:
                candidates.append((label, rows[0]))
            elif rows:
                uncertain.append(label)
    options = tuple(label for label, _ in candidates) + tuple(uncertain)
    if not options:
        return decision
    nominal = decision.admissible
    if nominal:
        options = (*options, "Independent nominal predication")
    chosen = 0
    reason = "SCOPE_NOT_COVERED"
    if len(options) > 1 or uncertain or not marked:
        chosen = None
        reason = "AMBIGUOUS"
        if selector:
            probe, answer = ask(
                selector,
                turn.source,
                decision.source[1:],
                text[decision.source[1] : decision.source[2]],
                Axis.ELLIPSIS,
                options,
                slot="ellipsis",
                offset=decision.source[1],
                grounds=("prior_predicate", "scope"),
            )
            probes.append(probe)
            if answer not in (None, "0", "?"):
                chosen = int(answer) - 1
                if nominal and chosen == len(options) - 1:
                    return replace(decision, probes=tuple(probes))
                reason = "SCOPE_NOT_COVERED"
            elif answer != "?":
                reason = "NO_ALTERNATIVE" if answer == "0" else "PROBE_NO_ANSWER"
    if chosen is None or chosen >= len(candidates):
        problem = issue(
            reason,
            decision.source,
            options,
            "scope / inherited roles",
            terminal=True,
            defer=bool(uncertain),
        )
        return replace(
            decision, recovery_rejected=True, issues=(problem,), probes=tuple(probes)
        )
    return candidates[chosen][1]


def _admit(prefix, decision, text, selector, candidate, probes, choose, issues):
    if candidate.previous_clause and any(
        a.rule == "controlled_infinitive" for a in candidate.reading.arcs
    ):
        from .composition import controlled
        from .prefix_pairs import PrefixPairs
        from .probe_templates import Focus

        local = PrefixPairs()
        for token, form in zip(
            candidate.tokens, candidate.reading.morphology, strict=True
        ):
            local.append(token, (form,), evaluate=False)

        def ask_restored(lo, hi, slot, axis, options):
            phrase = " ".join(t.surface for t in candidate.tokens[lo : hi + 1])
            return choose(
                0, len(prefix.tokens) - 1, slot, Focus(axis, target=phrase), options
            )

        regions = []
        proof = controlled(
            local,
            tuple(range(len(candidate.tokens))),
            ask_restored,
            regions,
            verified=candidate.reading.arcs,
        )
        if issues:
            return replace(decision, issues=tuple(issues), probes=tuple(probes))
        if (
            not proof
            or proof[2] != candidate.reading.roots
            or set(proof[1]) != set(candidate.reading.arcs)
        ):
            return replace(
                decision,
                issues=(
                    issue(
                        "SCOPE_NOT_COVERED",
                        decision.source,
                        "unverified control",
                        terminal=True,
                        defer=True,
                    ),
                ),
                probes=tuple(probes),
            )
        branch = proof[3]
        candidate = replace(
            candidate,
            regions=tuple(regions),
            scope=Scope(branch.operator, branch.anchors, proof[2], tree=branch),
        )
    result = replace(
        decision,
        complete=True,
        readings=1,
        expectations=(),
        issues=(),
        probes=tuple(probes),
        exclusions=(),
        reading=None,
        scope=None,
        roles=(),
        regions=(),
        recovery=replace(candidate, conditional=()),
    )

    return validate_recovery(result, text, selector, prefix)


def validate_recovery(decision, text, selector, prefix):
    from .rule_frontier import RulePrefix
    from .slots import validate_slots

    r = decision.recovery
    if any(a.label in {"acl", "acl:relcl"} for a in r.reading.arcs):
        from .dependent import nominal_children

        regions = list(r.regions)
        reading = nominal_children(r.reading, regions)
        if reading is None:
            return replace(
                decision,
                issues=(
                    issue(
                        "SCOPE_NOT_COVERED",
                        decision.source,
                        "nominal control",
                        terminal=True,
                        defer=True,
                    ),
                ),
            )
        r = replace(r, reading=reading, regions=tuple(regions))
        decision = replace(decision, recovery=r)
    expanded = replace(decision, reading=r.reading, scope=r.scope, regions=r.regions)
    local = None
    if isinstance(prefix, RulePrefix):
        local = RulePrefix(prefix.release)
        for token, form in zip(r.tokens, r.reading.morphology, strict=True):
            local.append(token, (form,))
    checked = validate_slots(expanded, r.tokens, text, selector, prefix=local)
    if checked.admissible and not all(
        supports_dependency(checked, a) for a in checked.reading.arcs
    ):
        checked = replace(
            checked,
            issues=(
                issue(
                    "SCOPE_NOT_COVERED",
                    checked.source,
                    "restored dependency",
                    terminal=True,
                    defer=True,
                ),
            ),
        )
    return replace(
        checked, reading=None, scope=None, recovery=replace(r, reading=checked.reading)
    )
