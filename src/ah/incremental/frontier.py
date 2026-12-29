from dataclasses import dataclass, replace

from .centres import LINKS, complete_centre, simple_centre, structures
from .prefix_pairs import finite
from .compiler import Attachment, Reading, compile_prefix
from .coordination import distribute, series
from .dependent import dependent_regions, infinitive
from .diagnostics import Issue, issue
from .dialogue import (
    QuestionExpectation,
    alternative_question,
    match_answer,
    question,
    question_constraints,
    relative_answer,
)
from .ellipsis import Distribution, Parallel, Recovery, advance_recovery, resolve_recovery
from .expectations import Expectation, open_expectations
from .grammar import universal
from .groups import Region, abbreviation, detached, discourse, insertion, project
from .morphology import Morph
from .nesting import nested
from .predication import modal_regions, short_predicate
from .probe_templates import Axis
from .probes import Probe, ask, best_site, restrict
from .scopes import Scope, clause, compose
from .slots import validate_slots
from .valency import with_valency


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
    regions: tuple[Region, ...] = ()

    recovery_rejected: bool = False

    @property
    def admissible(self):
        return (
            self.complete
            and not self.recovery_rejected
            and not self.query
            and (self.reading is not None or self.answer is not None or self.recovery is not None)
            and not any(i.blocks_frontier for i in self.issues)
            and not any(e.blocks_frontier for e in self.expectations)
        )


def excluded(compiled, before, supported, indices, valency=()):
    def remap(arc):
        return replace(arc, head=indices[arc.head], dependent=indices[arc.dependent])

    for (kind, i), domain in compiled.domains.items():
        if kind not in {"head", "morph"}:
            continue
        key = kind, i
        for value in domain:
            if value not in supported.get(key, ()):
                reason = "PROBE" if value in before.get(key, ()) else "NO_CLOSED_EXTENSION"
                if (key, value) in valency:
                    reason = "VALENCY"
                if indices is not None and isinstance(value, Attachment):
                    value = Attachment(remap(value.arc), remap(value.marker) if value.marker else None)
                yield ((kind, indices[i] if indices is not None else i), value, reason)


def grammar_choice(selector, source, tokens, text, probes, issues):
    def report(reason, *grounds, index):
        address = (source[0], tokens[index].start, tokens[index].end)
        issues.append(issue(reason, address, *grounds, terminal=True))

    def choose(left, right, slot, question, options):
        if not selector or issues:
            report("AMBIGUOUS", slot, index=left)
            return
        probe, answer = ask(
            selector,
            source[0],
            (tokens[left].start, tokens[right].end),
            text[source[1] : source[2]],
            question,
            options,
            slot=slot,
            offset=source[1],
            grounds=("grammar", slot),
        )
        probes.append(probe)
        if answer in (None, "0", "?"):
            report(
                {None: "PROBE_NO_ANSWER", "0": "NO_ALTERNATIVE", "?": "AMBIGUOUS"}[answer],
                probe,
                index=left,
            )
            return
        return int(answer) - 1
    return choose


def evaluate(prefix, engine, closed_engine, turn, text, questions, selector, *, boundary=None, project_calendar=None):
    tokens = prefix.tokens
    source = turn.source, tokens[0].start, tokens[-1].end
    continuable, waits = open_expectations(prefix, engine)
    issues = []
    probes = []
    terminal = boundary is not None

    def report(reason, *grounds, index=None, defer=False):
        span = (
            source
            if index is None
            else (turn.source, tokens[index].start, tokens[index].end)
        )
        issues.append(issue(reason, span, *grounds, terminal=terminal, defer=defer))

    exclusions = []

    joint = None

    def narrow(
        tokens, compiled, result, closed_engine=None, indices=None, *, bind_roles=False
    ):
        nonlocal joint
        before = result.supports()
        valency = set()
        while result.exists and not issues:
            supports = result.supports()
            if bind_roles:
                extended = with_valency(compiled, prefix, supports)
                if extended is not compiled:
                    compiled = extended
                    result = compiled.solve(closed_engine)
                    valid = result.supports()
                    for key, values in supports.items():
                        valency.update(
                            (key, item)
                            for item in values
                            if item not in valid.get(key, ())
                        )
                    if not result.exists:
                        report("NO_ALTERNATIVE", "valency")
                        break
                    supports = valid
            if not selector or result.count == 1:
                break
            site = best_site(tokens, compiled, supports, result)
            if not site:
                break
            _, key, token, slot, question_text, groups = site
            options = tuple(groups)
            probe, answer = ask(
                selector,
                turn.source,
                (token.start, token.end),
                text[source[1] : source[2]],
                question_text,
                options,
                slot=slot,
                offset=source[1],
                grounds=("closed_csp", f"supported_readings={result.count}"),
            )
            probes.append(probe)
            if answer in (None, "0", "?"):
                report(
                    {None: "PROBE_NO_ANSWER", "0": "NO_ALTERNATIVE", "?": "AMBIGUOUS"}[
                        answer
                    ],
                    probe,
                )
                break
            candidate = restrict(compiled, key, groups[options[int(answer) - 1]])
            reduced = candidate.solve(closed_engine)
            if not 0 < reduced.count < result.count:
                report("NO_ALTERNATIVE", probe)
                break
            probes[-1] = replace(probe, reduction=(result.count, reduced.count))
            compiled, result = candidate, reduced
        if bind_roles and any(kind=="role" for kind,_ in compiled.domains):
            joint = compiled
        exclusions.extend(excluded(compiled, before, result.supports(), indices, valency))
        return result

    choose = grammar_choice(selector, source, tokens, text, probes, issues)

    def parse(indices):
        local = project(prefix, indices)
        if any(
            finite(f) and not f.correction and f.lemma not in LINKS
            for d in local.domains
            for f in d
        ):
            ordinary = clause(prefix, indices, narrow)
            if ordinary or issues:
                return ordinary
        reading = complete_centre(
            local, lambda ts, c, r: narrow(ts, c, r, indices=indices)
        )
        if not reading:
            return clause(prefix, indices, narrow)
        return (
            dict(zip(indices, reading.morphology)),
            tuple(replace(a, head=indices[a.head], dependent=indices[a.dependent]) for a in reading.arcs),
            indices[reading.roots[0]],
        )

    compiled = compile_prefix(prefix, closed=True)
    if boundary == "?":
        compiled = question_constraints(compiled)
    result = compiled.solve(closed_engine)
    if terminal and result.count > 1 and prefix.expand_spelling(result.supports()):
        continuable, waits = open_expectations(prefix, engine)
        compiled = compile_prefix(prefix, closed=True)
        if boundary == "?":
            compiled = question_constraints(compiled)
        result = compiled.solve(closed_engine)
    regions = []
    if not terminal:
        from ah.russian_grammar.parser import AnalysisBudgetExceeded

        try:
            if not result.exists:
                from .nominal_projection import open_groups

                count = open_groups(prefix)
                if count:
                    return Decision(
                        source,
                        True,
                        True,
                        count,
                        (
                            Expectation(
                                len(tokens) - 1, "group_predication", "1", "boundary"
                            ),
                        ),
                        (),
                    )
            if not result.exists and next(structures(prefix), None):
                # The prefix has a complete non-verbal analysis, but a later
                # word may still turn the same group into an argument.
                return Decision(
                    source,
                    True,
                    True,
                    sum(s.count for _, _, s in structures(prefix)),
                    (Expectation(len(tokens) - 1, "predication", "1", "boundary"),),
                    (),
                )
            if advance_recovery(prefix, source):
                continuable = True
                waits = (
                    *waits,
                    Expectation(len(tokens) - 1, "parallel", "1", "boundary"),
                )
        except AnalysisBudgetExceeded as exc:
            report("COMPUTATION_LIMIT", str(exc))
    if boundary == "?" and not result.exists:
        alternative = alternative_question(turn, prefix, text)
        if alternative:
            return Decision(source, continuable, True, 1, (), (), query=alternative)
        # Reuse the same agreement and patient constraints for a passive question.
        if any(f.pos == "PRTS" for forms in prefix.domains for f in forms):
            part = short_predicate(prefix, narrow)
            if part:
                reading, scope = part
                query = question(turn, tokens, reading, text)
                if query is not None:
                    return Decision(source, continuable, True, 1, (), (), tuple(probes),
                                    reading=reading, query=query, scope=scope)
    structured = None
    ordinary_selected = False
    if (
        terminal
        and boundary != "?"
        and not project_calendar
        and not probes
        and not issues
    ):
        from ah.russian_grammar.parser import AnalysisBudgetExceeded

        from .nominal_projection import (
            count_layouts,
            project_groups,
            series_layouts,
            collective_layouts,
        )

        try:
            from .degrees import parallel_comparison

            structured = parallel_comparison(prefix, choose, regions, result.exists)
            if structured is False:
                structured = None
                ordinary_selected = True
            if not structured and not probes and not issues:
                resolved = resolve_recovery(
                    prefix, Decision(source, continuable, True, 0, (), ()),
                    turn, text, selector, Parallel(result.exists),
                )
                if resolved is not None:
                    return resolved
            if not result.exists and not issues and not probes and not structured:
                structured = project_groups(
                    prefix, series_layouts, narrow, choose, regions
                )
            if (
                not structured
                and not probes
                and not issues
                and any(
                    any(f.pos == "NUMR" or "NUMB" in f.grammemes for f in domain)
                    for domain in prefix.domains
                )
            ):
                structured = project_groups(
                    prefix, count_layouts, narrow, choose, regions
                )
            if not result.exists and not structured and not probes and not issues:
                structured = project_groups(
                    prefix, collective_layouts, narrow, choose, regions
                )
        except AnalysisBudgetExceeded as exc:
            report("COMPUTATION_LIMIT", str(exc))
            return Decision(source, continuable, terminal, 0, (), tuple(issues))
    if terminal and boundary != "?" and not result.exists and not structured and not probes and not issues:
        from .degrees import coordinated
        structured = coordinated(prefix, choose, regions)
    if (
        not structured and not probes and not issues and terminal
        and boundary != "?"
        and not result.exists
        and any(t.surface in {",", ";", ":"} for t in tokens)
    ):
        from .dependent import relative_clause

        structured = relative_clause(prefix, narrow, choose, regions)
        if not structured and not probes and not issues:
            structured = nested(prefix, parse, choose, regions)
    if (
        terminal
        and boundary != "?"
        and not structured
        and not regions
        and not probes
        and not issues
    ):
        # A comparative homonymous with a preposition must keep both readings.
        if not result.exists and any(
            f.pos == "COMP" and not f.correction for d in prefix.domains for f in d
        ):
            from .degrees import compare

            structured = compare(prefix, choose, regions)
        if not structured and not issues:
            structured = simple_centre(
                prefix, narrow, choose, turn.function, result.exists
            )
    if terminal and boundary != "?" and not structured and not regions and not probes and not issues:
        structured = compose(prefix, narrow, choose if selector and not result.exists else None)
    if (
        terminal
        and boundary != "?"
        and not structured
        and not regions
        and not probes
        and not issues
        and not result.exists
    ):
        structured = nested(prefix, parse, choose, regions)
    if terminal and boundary != "?" and not structured and not probes and not result.exists:
        structured = series(prefix, choose, regions)
    distributed = next((r for r in regions if r.kind == "distributed"), None)
    if structured and distributed and not issues:
        return resolve_recovery(
            prefix, Decision(source, continuable, True, 0, (), (), tuple(probes)),
            turn, text, selector, Distribution(structured[0], distributed),
        )
    if structured and not structured[1].tree:
        reading, scope = structured
        updated, scope = distribute(reading, scope, choose, regions,tokens)
        structured = (updated, scope) if updated else None
    if terminal and boundary != "?" and not structured and not probes and not result.exists and not regions:
        if not issues:
            structured = short_predicate(prefix, narrow)
    if terminal and boundary != "?" and not structured and not probes and not result.exists:
        from .composition import composition
        structured = composition(prefix, narrow, choose, regions)
        if not structured and not probes and not issues and not regions:
            structured = infinitive(prefix, choose, regions)
    if terminal and not structured and not result.exists and not probes and not issues:
        regions.extend(dependent_regions(prefix, choose))
    if terminal and boundary != "?" and not structured and not probes and not result.exists and not regions:
        part = abbreviation(prefix, parse, choose, regions)
        if not part and not probes and not issues and not regions:
            part = detached(prefix, parse, choose)
        if not part and not probes and not issues:
            part = insertion(prefix, parse, choose)
        if not part and not probes and not issues and not regions:
            part = discourse(prefix, parse, choose, regions)
        if part:
            forms, arcs, root = part
            structured = (
                Reading(tuple(forms[i] for i in range(len(tokens))), arcs, (root,), ()),
                Scope("ATOM", (), (root,)),
            )
    if not structured and not probes and not issues and regions and all(
        region.kind == "discourse" for region in regions
    ):
        return Decision(source, continuable, True, 0, (), (), regions=tuple(regions))
    if not structured and (issues or regions or (probes and not ordinary_selected)):
        if not issues:
            report("SCOPE_NOT_COVERED", "composition", defer=True)
        return Decision(
            source,
            continuable,
            False,
            0,
            waits,
            tuple(issues),
            tuple(probes),
            exclusions=tuple(exclusions),
            regions=tuple(regions),
        )
    if structured:
        reading, scope = structured
        return validate_slots(
            Decision(
                source,
                continuable,
                True,
                1,
                (),
                (),
                tuple(probes),
                reading=reading,
                scope=scope,
                regions=tuple(regions),
                exclusions=tuple(exclusions),
            ),
            tokens,
            text,
            selector,
            prefix=prefix,
        )
    exclusions.clear()
    if terminal and any(universal(v) for domain in prefix.domains for v in domain):
        report("SCOPE_NOT_COVERED", "quantifier", defer=True)
    if terminal and not issues and not result.exists and boundary != "?":

        def answer_decision(candidate):
            d = Decision(source, continuable, True, 1, (), (), tuple(probes), answer=candidate)
            if len(tokens) == 1:
                return d
            forms, arcs, root = relative_answer(prefix)
            local = Reading(forms, arcs, (root,), ())
            return validate_slots(replace(d, reading=local), tokens, text, selector, prefix=prefix)

        candidates = match_answer(turn, prefix, questions)
        if len(candidates) == 1 and turn.reply_to and not issues:
            return answer_decision(candidates[0])
        if candidates and selector and not issues:
            options = tuple(
                f"{item.excerpt} / {item.query.requested_roles[0].value} "
                f"[{item.turn.source}:{item.span[0]},{item.span[1]}) / {form.lemma}"
                for item, form in candidates
            )
            if len(set(options)) == len(options):
                probe, answer = ask(
                    selector,
                    turn.source,
                    source[1:],
                    text[source[1] : source[2]],
                    Axis.DIALOGUE,
                    options,
                    slot="dialogue",
                    offset=source[1],
                    grounds=("participants", "scope", "requested_case"),
                )
                probes.append(probe)
                if answer not in (None, "0", "?"):
                    return answer_decision(candidates[int(answer) - 1])
                report(
                    {None: "PROBE_NO_ANSWER", "0": "NO_RELATION", "?": "AMBIGUOUS"}[answer],
                    probe,
                )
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
    # A numeral governing a genitive may also be the day of a month.
    # Resolve this structural distinction before requesting the role of a count.
    if project_calendar and boundary != "?" and result.exists and not issues and not probes:
        projected = project_calendar(Decision(source, continuable, False, result.count, waits, ()))
        if projected.complete or projected.probes or projected.issues:
            return projected
    if terminal:
        result = narrow(
            tokens,
            compiled,
            result,
            closed_engine,
            bind_roles=hasattr(prefix, "selected_rules"),
        )
    reading = query = None
    structural_count = result.count
    if terminal and result.exists and not issues:
        supported = result.supports()
        if joint and all(
            len(v) == 1
            for (kind, _), v in supported.items()
            if kind in {"morph", "head"}
        ):
            structural_count = 1

        if structural_count > 1:
            report("AMBIGUOUS", structural_count)
    if terminal and structural_count == 1 and not issues:
        reading = compiled.reading(
            {
                key: next(iter(values))
                for key, values in supported.items()
                if key[0] in {"morph", "head"}
            }
        )
        if boundary == "?":
            from .voice import resolve_voice
            reading = resolve_voice(reading, choose)
            if reading is not None:
                query = question(turn, tokens, reading, text)
            if query is None and not issues:
                report("SCOPE_NOT_COVERED", "query", defer=True)
    if not terminal:
        before = result.supports()
        exclusions.extend(excluded(compiled, before, before, None))
    decision = Decision(
        source,
        continuable,
        result.exists,
        structural_count,
        waits,
        tuple(issues),
        tuple(probes),
        reading,
        query,
        exclusions=tuple(exclusions),
    )
    if terminal and not decision.admissible:
        decision = replace(decision, regions=tuple(modal_regions(prefix)))
    return (
        validate_slots(
            decision,
            tokens,
            text,
            selector,
            prefix=prefix,
            joint=joint,
            engine=closed_engine,
        )
        if decision.admissible
        else decision
    )
