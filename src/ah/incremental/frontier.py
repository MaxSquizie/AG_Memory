from dataclasses import dataclass, replace

from .ellipsis import Recovery
from .compiler import Reading, compile_prefix
from .morphology import Morph
from .constraints import TableFactor
from .diagnostics import Issue, issue
from .dialogue import QuestionExpectation, match_answer, question, question_constraints, relative_answer
from .expectations import Expectation, pending
from .slots import validate_slots
from .scopes import Scope, compose
from .probes import Probe, ask, attachment_site, morphology_site


@dataclass(frozen=True, slots=True)
class Decision:
    source: tuple[str, int, int]
    continuable: bool
    complete: bool
    readings: int
    expectations: tuple[Expectation, ...]
    issues: tuple[Issue, ...]
    probes: tuple[Probe, ...] = ()
    reading: Reading | None = None
    query: QuestionExpectation | None = None
    answer: tuple[QuestionExpectation, Morph] | None = None

    scope: Scope | None = None
    recovery: Recovery | None = None
    exclusions: tuple = ()
    roles: tuple[tuple[int, str], ...] = ()

    @property
    def admissible(self):
        return (
            self.complete
            and not self.query
            and (self.reading is not None or self.answer is not None or self.recovery is not None)
            and not any(i.blocks_frontier for i in self.issues)
            and not any(e.blocks_frontier for e in self.expectations)
        )


def evaluate(prefix, engine, closed_engine, turn, text, questions, selector, *, boundary=None):
    tokens = prefix.tokens
    source = turn.source, tokens[0].start, tokens[-1].end
    opened = compile_prefix(prefix).solve(engine)
    issues = []
    probes = []
    terminal = boundary is not None

    def report(reason, *grounds, index=None, defer=False):
        span = source if index is None else (turn.source, tokens[index].start, tokens[index].end)
        issues.append(issue(reason, span, *grounds, terminal=terminal, defer=defer))

    waits = tuple(pending(prefix, opened.supports()))
    compiled = compile_prefix(prefix, closed=True)
    if boundary == "?":
        compiled = question_constraints(compiled)
    result = compiled.solve(closed_engine)
    structured = compose(prefix) if terminal and boundary != "?" else None
    if structured:
        reading, scope = structured
        return validate_slots(
            Decision(source, opened.exists, True, 1, (), (), reading=reading, scope=scope), tokens, text, selector
        )
    if terminal and any(v.lemma == "каждый" for domain in prefix.domains for v in domain):
        report("SCOPE_NOT_COVERED", "quantifier", defer=True)
    if terminal and not issues and not result.exists and boundary != "?":

        def answer_decision(candidate):
            d = Decision(source, opened.exists, True, 1, (), (), tuple(probes), answer=candidate)
            if len(tokens) == 1:
                return d
            forms, arcs, root = relative_answer(prefix)
            local = Reading(forms, arcs, (root,), ())
            return validate_slots(replace(d, reading=local), tokens, text, selector)

        candidates = match_answer(turn, prefix, questions)
        if len(candidates) == 1 and turn.reply_to and not issues:
            return answer_decision(candidates[0])
        if candidates and selector and not issues:
            options = tuple(
                f"{item.query.predicate.surface} / {item.query.requested_roles[0].value} "
                f"[{item.turn.source}:{item.span[0]},{item.span[1]}) / {form.lemma}"
                for item, form in candidates
            )
            if len(set(options)) == len(options):
                probe, answer = ask(
                    selector,
                    turn.source,
                    source[1:],
                    text[source[1] : source[2]],
                    "Which question does this reply answer?",
                    options,
                )
                probes.append(probe)
                if answer not in (None, "0", "?"):
                    return answer_decision(candidates[int(answer) - 1])
                report({None: "PROBE_NO_ANSWER", "0": "NO_RELATION", "?": "AMBIGUOUS"}[answer], probe)
        if candidates and not issues:
            report("AMBIGUOUS" if len(candidates) > 1 else "NO_RELATION", "reply_to")
    if not result.exists:
        for wait in waits:
            report("PENDING_CONTROL", wait, index=wait.token)
        for diagnostic in compiled.diagnostics:
            if diagnostic.code != "NO_ALTERNATIVE" or (terminal and not waits):
                report(
                    diagnostic.code,
                    "compiler",
                    index=diagnostic.token,
                    defer=diagnostic.code in {"RULE_GAP", "SCOPE_NOT_COVERED"},
                )
        if not issues:
            report("NO_PARSE_VERIFIED" if terminal else "PENDING_CONTROL", "closed")
    before = result.supports()
    while terminal and selector and result.count > 1 and not issues:
        supports = result.supports()
        site = morphology_site(tokens, supports, lemmas=True)
        attachment = attachment_site(tokens, supports)
        if not site and attachment:
            key, token, heads, options = attachment
            groups = [[v for v in supports[key] if v.arc.head == head] for head in heads]
            question_text = f"Which word governs {token.surface} [{token.start},{token.end})?"
        else:
            site = site or morphology_site(tokens, supports, lemmas=False)
            if not site:
                break
            key, token, groups, question_text, options = site
        probe, answer = ask(
            selector, turn.source, (token.start, token.end), text[source[1] : source[2]], question_text, options
        )
        probes.append(probe)
        if answer in (None, "0", "?"):
            report({None: "PROBE_NO_ANSWER", "0": "NO_ALTERNATIVE", "?": "AMBIGUOUS"}[answer], probe)
            break
        rows = [(v,) for v in groups[int(answer) - 1]]
        compiled = replace(compiled, factors=(*compiled.factors, TableFactor((key,), rows)))
        result = compiled.solve(closed_engine)
    reading = query = None
    if terminal and result.count > 1 and not issues:
        report("AMBIGUOUS", result.count)
    if terminal and result.count == 1 and not issues:
        reading = compiled.reading({key: next(iter(values)) for key, values in result.supports().items()})
        if boundary == "?":
            query = question(turn, tokens, reading)
            if query is None:
                report("SCOPE_NOT_COVERED", "query", defer=True)
    supported = result.supports() if probes else before
    exclusions = []
    for key, domain in compiled.domains.items():
        if key[0] not in {"head", "morph"}:
            continue
        for value in domain:
            if value in supported.get(key, ()):
                continue
            reason = "PROBE" if value in before.get(key, ()) else "NO_CLOSED_EXTENSION"
            exclusions.append((key, value, reason))
    decision = Decision(
        source,
        opened.exists,
        result.exists,
        result.count,
        waits,
        tuple(issues),
        tuple(probes),
        reading,
        query,
        exclusions=tuple(exclusions),
    )
    return validate_slots(decision, tokens, text, selector) if decision.admissible else decision
