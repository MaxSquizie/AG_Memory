from dataclasses import dataclass, replace

from ah.russian_grammar.parser import Occurrence

from .compiler import Reading
from .diagnostics import issue
from .grammar import CONTRAST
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
    marked = tokens[start + 1].surface in {"—", "–", "-"}
    if not marked and not (turn.reply_to or start):
        return decision
    rest = start + 1 + int(marked)
    if len(tokens) <= rest:
        return decision
    if any(finite(f) for domain in prefix.domains for f in domain):
        return decision
    if not any(f.case == "nomn" for f in prefix.domains[start]):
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
        for root in d.reading.roots:
            verb = step.tokens[root]
            label = f"{verb.surface} [{d.source[0]}:{verb.start},{verb.end})"
            if d.scope or len(d.reading.roots) != 1:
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
    return replace(
        checked, reading=None, scope=None, recovery=replace(r, reading=checked.reading)
    )
