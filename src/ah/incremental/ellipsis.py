from dataclasses import dataclass, replace

from ah.russian_grammar.parser import Occurrence

from .compiler import Reading
from .diagnostics import issue
from .grammar import CONTRAST, supports_dependency
from .prefix_pairs import finite
from .probe_templates import Axis
from .probes import ask
from .scopes import Scope


@dataclass(frozen=True, slots=True)
class Recovery:
    antecedent: tuple[str, int, int]
    fragments: tuple[tuple[str, int, int], ...]
    tokens: tuple[Occurrence, ...]
    reading: Reading
    scope: Scope | None = None
    inherited: tuple[int, ...] = ()
    regions: tuple = ()
    conditional: tuple[int, ...] = ()
    previous_clause: bool = False


def recover(prefix, decision, turn, text, history, selector):
    tokens = prefix.tokens
    start = int(
        any(
            f.pos == "CONJ" and f.lemma in CONTRAST and not f.correction
            for f in prefix.domains[0]
        )
    )
    if len(tokens) < start + 2:
        return decision
    marked = any(t.surface in {"—", "–", "-"} for t in tokens[start:])
    if not marked and not (turn.reply_to or start):
        return decision
    if decision.probes or any(i.code == "COMPUTATION_LIMIT" for i in decision.issues):
        return decision
    if any(finite(f) for domain in prefix.domains for f in domain) and not (
        start or turn.reply_to
    ):
        return decision
    candidates = []
    uncertain = []
    probes = []
    for step in history:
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
            d.scope is not None and d.scope.operator == "EMBED"
            and any(a.rule == "controlled_infinitive" for a in d.reading.arcs)
        )
        for root in (d.reading.roots[:1] if controlled else d.reading.roots):
            verb = step.tokens[root]
            label = f"{verb.surface} [{d.source[0]}:{verb.start},{verb.end})"
            if not controlled and ((d.scope and d.scope.operator != "ATOM") or len(d.reading.roots) != 1):
                uncertain.append(label)
                continue
            from ah.russian_grammar.parser import AnalysisBudgetExceeded

            from .gap_alignment import continuations

            try:
                rows = list(
                    dict.fromkeys(continuations(step, prefix, decision.source, start))
                )
                if len(rows) == 1:
                    candidates.append((label, rows[0]))
                elif rows:
                    uncertain.append(label)
            except AnalysisBudgetExceeded as exc:
                return replace(
                    decision,
                    issues=(
                        issue(
                            "COMPUTATION_LIMIT",
                            decision.source,
                            str(exc),
                            terminal=True,
                        ),
                    ),
                )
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
                    return replace(decision, probes=(*decision.probes, *probes))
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
        return replace(decision, issues=(problem,), probes=tuple(probes))
    candidate = candidates[chosen][1]
    for j in candidate.conditional:
        origin, a, b = candidate.fragments[j]
        relation = next(
            (arc.label for arc in candidate.reading.arcs if arc.dependent == j), "root"
        )
        answer = None
        if selector:
            probe, answer = ask(
                selector,
                turn.source,
                decision.source[1:],
                text[decision.source[1] : decision.source[2]],
                Axis.RESTORATION,
                (
                    f"Restore {relation}: {candidate.tokens[j].surface} [{origin}:{a},{b})",
                    "No transfer",
                ),
                slot="ellipsis",
                offset=decision.source[1],
                grounds=("antecedent", origin, relation),
            )
            probes.append(probe)
        if answer != "1":
            return replace(
                decision,
                issues=(
                    issue(
                        "AMBIGUOUS" if answer in {None, "?"} else "NO_ALTERNATIVE",
                        decision.source,
                        "transfer",
                        terminal=True,
                    ),
                ),
                probes=tuple(probes),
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
        recovery=candidates[chosen][1],
    )

    return validate_recovery(result, text, selector, prefix)


def validate_recovery(decision, text, selector, prefix):
    from .rule_frontier import RulePrefix
    from .slots import validate_slots

    r = decision.recovery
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
        checked = replace(checked, issues=(issue(
            "SCOPE_NOT_COVERED", checked.source, "restored dependency",
            terminal=True, defer=True,
        ),))
    return replace(
        checked, reading=None, scope=None, recovery=replace(r, reading=checked.reading)
    )
