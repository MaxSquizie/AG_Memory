from .probe_templates import Axis
from .grammar import CONTRAST
from dataclasses import dataclass, replace

from ah.russian_grammar.parser import Occurrence

from .compiler import Reading
from .diagnostics import issue
from .prefix_pairs import PrefixPairs, finite
from .probes import ask
from .scopes import Scope, clause


@dataclass(frozen=True, slots=True)
class Recovery:
    antecedent: tuple[str, int, int]
    fragments: tuple[tuple[str, int, int], ...]
    tokens: tuple[Occurrence, ...]
    reading: Reading
    scope: Scope | None = None
    inherited: tuple[int,...]=()


def recover(prefix, decision, turn, text, history, selector):
    tokens = prefix.tokens
    start = int(any(f.pos=="CONJ" and f.lemma in CONTRAST and not f.correction for f in prefix.domains[0]))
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
            if (
                len(d.reading.roots) == 1
                and not d.scope
                and any(a.label == "obj" for a in d.reading.arcs)
            ):
                from .parallel import continuation
                from ah.russian_grammar.parser import AnalysisBudgetExceeded

                try:
                    candidate = continuation(step, prefix, decision.source, start)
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
                if candidate:
                    candidates.append((label, candidate))
                continue
            if d.scope or not any(f.pos in {"NOUN","NPRO"} for domain in prefix.domains[rest:] for f in domain):
                uncertain.append(label)
                continue
            pattern = sorted(a.label for a in d.reading.arcs if a.head == root)
            if "nsubj" not in pattern or "neg" in pattern or len(pattern) < 2:
                continue
            local = PrefixPairs()
            offset = 0
            pieces = []
            for token, domain, source in (
                (tokens[start], prefix.domains[start], turn.source),
                (verb, (d.reading.morphology[root],), d.source[0]),
                *(
                    (tokens[i], prefix.domains[i], turn.source)
                    for i in range(rest, len(tokens))
                ),
            ):
                pieces.append((source, token.start, token.end))
                local.append(
                    Occurrence(token.surface, offset, offset + len(token.surface)),
                    domain,
                )
                offset += len(token.surface) + 1
            parsed = clause(local, tuple(range(len(pieces))))
            if not parsed:
                continue
            forms, arcs, head = parsed
            if sorted(a.label for a in arcs if a.head == head) != pattern:
                continue
            if not any(a.head == head and a.label == "nsubj" and a.dependent == 0 for a in arcs):
                continue
            if any(a.label not in {"nsubj", "obj", "amod", "nmod", "nummod", "compound", "flat"} for a in arcs):
                continue
            reading = Reading(tuple(forms.values()), arcs, (head,), ())
            candidates.append(
                (label, Recovery(d.source, tuple(pieces), local.tokens, reading))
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
    return replace(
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
