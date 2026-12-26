import re
from dataclasses import asdict, dataclass, replace
from itertools import chain

from ah.russian_grammar.parser import Occurrence
from .segmentation import internal_period, source_tokens, syntax_tokens

from .dialogue import Turn
from .ellipsis import recover
from .groups import delimit
from .frontier import Decision, evaluate
from .incremental_solver import IncrementalSolver
from .prefix_pairs import PrefixPairs
from .separators import SolverMetrics
from .syntax import Forest
from .reconsider import Review, changed_support, reconsider
from .costs import Costs, Exhausted
from .syntax_selection import short_projection


@dataclass(frozen=True, slots=True)
class Step:
    tokens: tuple[Occurrence, ...]
    boundary: str | None
    decision: Decision
    event_point: int | None = None
    discourse_scope: str = "default"
    domains: tuple = ()
    arcs: tuple = ()
    pair_checks: int = 0
    reading_checks: int = 0
    metrics: tuple[SolverMetrics, ...] = ()
    speaker: str | None = None
    addressee: str | None = None
    time_anchor: str | None = None
    syntax_tokens: tuple = ()
    syntax: Forest | None = None
    rule_matches: tuple = ()
    review: Review | None = None


class Driver:
    def __init__(self, selector=None, *, require_commit=False, memory=None, costs=None, replay_only=False, release=None):
        self.replay_only = replay_only
        if memory and release and release.sha256 != memory.release.sha256:
            raise ValueError("MISMATCHED_RELEASE")
        self.release = memory.release if memory else release.pin() if release else None
        from .probe_templates import Templates
        self.templates = Templates(memory.conversation.journal if memory else None)
        self.costs = costs or (Costs.from_release(self.release) if self.release else Costs())
        self.memory = memory
        self.require_commit = require_commit or memory is not None
        self.selector = selector
        self.questions = {}
        self.history = {}
        self.breaks = {}
        if memory:
            memory.conversation.restore_questions(self)

    def new_prefix(self):
        from .rule_frontier import RulePrefix
        if self.release and self.release.manifest["schema_version"] == "v8" and self.release.entries("SyntaxRules"):
            return RulePrefix(self.release)
        return PrefixPairs()

    def settle_answer(self, decision, applied):
        original, _ = decision.answer
        key = original.turn.source, *original.span
        current = self.questions[key]
        if applied == (decision.source in current.answers):
            return
        answers = tuple(a for a in current.answers if a != decision.source)
        if applied:
            answers = (*answers, decision.source)
        self.questions[key] = replace(
            current, state="ANSWERED" if answers else "OPEN", answers=answers
        )

    def process(self, text: str, turn: Turn) -> tuple[Step, ...]:
        if not isinstance(text, str):
            stream = self.portions(turn)
            for ordinal, content in text:
                stream.feed(ordinal, content)
            return stream.finish()
        from .execution import InputRun
        reader = InputRun(self, turn, text).wrap(self._reader(turn))
        next(reader)
        try:
            reader.send((text, True))
        except StopIteration as done:
            return done.value
        raise RuntimeError("Unfinished input")

    def portions(self, turn, *, revision=None, journal=None):
        from .portions import PortionStream

        return PortionStream(self, turn, revision=revision, journal=journal)

    def _reader(self, turn, checkpoints=()):
        if not turn.source:
            raise ValueError("Source and text required")
        if (
            self.memory
            and turn.source not in self.history
            and turn.source in self.memory.conversation.entries
        ):
            self.memory.conversation.restore(self, turn.source)
        prior = self.history.get(turn.source)
        if prior and turn.source_revision <= prior[0].source_revision:
            if prior[0] != turn:
                raise ValueError("Source revision conflict")
            offset = 0
            while True:
                chunk, final = yield ()
                if not prior[1].startswith(chunk, offset):
                    raise ValueError("Source revision conflict")
                offset += len(chunk)
                if final:
                    if offset != len(prior[1]):
                        raise ValueError("Source revision conflict")
                    return prior[2]
        text = ""
        restored = {
            tuple(f["source"]): f for row in checkpoints for f in row["fragments"]
        }
        confirmed = {tuple(f["source"]): row for row in checkpoints for f in row["fragments"]}
        if restored:
            from .conversation import Playback

            playback = Playback(restored.values())
            self.memory.conversation.restore_outcomes(restored.values())
        steps = []
        questions = dict(self.questions)
        prefix = self.new_prefix()
        opened, closed = IncrementalSolver(), IncrementalSolver()

        forest = None

        paused = {}

        def advance(boundary, end=None):
            nonlocal forest
            from .diagnostics import issue
            from .runtime import Outcome
            source = (turn.source, prefix.tokens[0].start, prefix.tokens[-1].end)
            size = len(steps)
            try:
                with self.costs.window((turn.source, turn.source_revision, source[1])):
                    if boundary:
                        saved = getattr(playback if source in restored else self.selector, "stops", {})
                        if isinstance(saved, dict) and source in saved:
                            from .costs import Charge
                            data = saved[source]
                            raise Exhausted(Charge(**{**data, "source": tuple(data["source"])}))
                    if source[1] in paused:
                        raise Exhausted(paused[source[1]])
                    advance_checked(boundary, end)
            except Exhausted as exc:
                paused[source[1]] = exc.receipt
                problem = issue("COMPUTATION_LIMIT", source, asdict(exc.receipt), terminal=bool(boundary), defer=True)
                decision = Decision(source, True, False, 0, (), (problem,))
                del steps[size:]
                steps.append(Step(prefix.tokens, boundary, decision, domains=prefix.domains, arcs=prefix.arcs))
                if boundary:
                    forest = None
                    if self.memory:
                        self.memory.current = None
                        self.memory.outcomes.setdefault(source, Outcome()).error = str(exc)
                        if not final and source not in restored:
                            self.memory.conversation.save(turn, text, steps[-1:], breaks, probes, partial=True)
            finally:
                if boundary and source in confirmed:
                    from .execution import active_run
                    row = confirmed[source]
                    self.costs.restore(row.get("costs", {}))
                    run = active_run.get()
                    if run:
                        run.ordinal = row.get("ordinal", run.ordinal)

        def advance_checked(boundary, end=None):
            nonlocal forest
            address = (turn.source, prefix.tokens[0].start, prefix.tokens[-1].end)
            replayed = boundary and address in restored
            selector = playback if replayed else self.selector
            if boundary and self.memory and not replayed:
                if prior:
                    self.memory.outcomes.pop(
                        (turn.source, prefix.tokens[0].start, prefix.tokens[-1].end),
                        None,
                    )
                self.memory.begin(text, turn, prefix, end or prefix.tokens[-1].end)
                if getattr(type(selector), "automatic", False) or boundary == "?":
                    from .contextual import prepare

                    prepare(self.memory, turn, prefix, steps, text)
                if (
                    self.memory.conversation.feedback
                    and not turn.replacement
                    and (
                        hasattr(type(selector), "select_probe")
                        or hasattr(type(selector), "select_options")
                    )
                ):
                    from .learning import Assisted

                    address = (
                        turn.source,
                        prefix.tokens[0].start,
                        prefix.tokens[-1].end,
                    )
                    selector = Assisted(
                        selector, self.memory, turn, self.memory.outcomes[address]
                    )
            def project_calendar(partial):
                nonlocal forest
                projected, forest = short_projection(forest, partial, text, selector, prefix=prefix)
                return projected

            def evaluate_current():
                return evaluate(
                    prefix, opened, closed, turn, text, questions.values(),
                    selector, boundary=boundary, project_calendar=project_calendar if has_date else None,
                )

            previous_chart = forest
            view = syntax_tokens(prefix.tokens)
            if forest is None or view != forest.tokens:
                forest = Forest(view, forest)
            has_date = boundary and view == prefix.tokens and any(
                label == "calendar_day" for edges in forest.options for _, label in edges
            )
            decision = evaluate_current()
            review = changed_support(previous_chart, forest) if not boundary else None
            if (len(view) > 1 and view == prefix.tokens and not decision.probes
                    and not decision.complete and not forest.count and boundary != "?"):
                if boundary and steps and not self.memory:
                    review = steps[-1].review
                else:
                    history = (s for _, _, group in self.history.values() for s in group
                               if s.boundary and s.decision.source[0] != turn.source)
                    review = reconsider(
                        prefix, forest, turn, chain(history, steps) if not self.memory else (),
                        (self.memory.current if boundary else self.memory.open_references)
                        if self.memory and not replayed else None,
                        address, text,
                    )
            if (
                boundary and not decision.complete and not decision.probes
                and decision.issues
                and all(i.code in {"NO_GLOBAL_PARSE", "UNRESOLVED"} for i in decision.issues)
                and prefix.expand_spelling(review=review)
            ):
                decision = evaluate_current()
            if (
                boundary
                and boundary != "?"
                and (
                    not decision.complete
                    or (
                        self.memory
                        and decision.admissible
                        and decision.reading
                        and any(
                            a.rule == "nominal_predication"
                            for a in decision.reading.arcs
                        )
                    )
                )
                and not any(i.code == "NO_FRAME" for i in decision.issues)
            ):
                previous = [
                    s
                    for _, _, group in self.history.values()
                    for s in group
                    if s.boundary
                ]
                if self.memory and not replayed:
                    previous = self.memory.antecedents(self, turn, previous)
                decision = recover(
                    prefix,
                    decision,
                    turn,
                    text,
                    (*previous, *steps),
                    playback if replayed else self.selector,
                )
            if boundary and boundary != "?" and view == prefix.tokens:
                decision, forest = short_projection(
                    forest, decision, text, playback if replayed else self.selector, prefix=prefix
                )
            rules = getattr(prefix, "rules", None)
            if rules and decision.reading and len(decision.reading.morphology) == len(prefix.tokens):
                rules = prefix.selected_rules(decision.reading.morphology)
            if rules and rules.pending:
                decision = replace(decision, expectations=(*decision.expectations, *rules.pending))
                if any(e.blocks_frontier for e in rules.pending):
                    from .diagnostics import issue
                    decision = replace(decision, complete=False, reading=None,
                        issues=(*decision.issues, issue("COMPUTATION_LIMIT", address, "SyntaxRules", terminal=bool(boundary), defer=True)))
            steps.append(
                Step(
                    prefix.tokens,
                    boundary,
                    decision,
                    turn.event_point,
                    turn.scope,
                    prefix.domains,
                    prefix.arcs,
                    prefix.pair_checks,
                    prefix.reading_checks,
                    (opened.last_metrics, closed.last_metrics),
                    turn.speaker,
                    turn.addressee,
                    turn.time_anchor,
                    view,
                    forest,
                    rules.matches if rules else (),
                    review,
                )
            )
            if boundary:
                forest = None
                if self.memory and not replayed:
                    self.questions = questions
                    self.history[turn.source] = turn, text, tuple(steps)
                    try:
                        self.memory.finish(self, steps[-1], text)
                        if not final:
                            self.memory.conversation.save(
                                turn, text, steps[-1:], breaks, probes, partial=True
                            )
                    finally:
                        if prior:
                            self.history[turn.source] = prior
                        else:
                            del self.history[turn.source]
            if decision.query and (
                not self.memory
                or self.memory.outcomes[decision.source].act["function"] == "QUESTION"
            ):
                questions[decision.source] = decision.query
            if decision.answer and decision.admissible and not self.require_commit:
                item, _ = decision.answer
                questions[item.turn.source, *item.span] = replace(
                    item, state="ANSWERED", answers=(*item.answers, decision.source)
                )

        previous_end = 0
        stack = []
        from .speech import separate
        from .segmentation import stable_tokens

        breaks, probes = (
            self.breaks.get(turn.source, ((), ())) if not prior else ((), ())
        )
        if checkpoints:
            breaks = checkpoints[0]["breaks"]
            from .probes import Probe

            probes = tuple(Probe(**data) for data in checkpoints[0]["boundary_probes"])
        base = cursor = emitted = 0
        speech_pending = bool(
            not checkpoints
            and self.memory
            and self.selector
            and not turn.reply_to
            and turn.function == "AUTO"
        )
        while True:
            chunk, final = yield tuple(steps[emitted:])
            emitted = len(steps)
            text += chunk
            if final and not text.strip():
                raise ValueError("Source and text required")
            if turn.replacement and not final:
                continue
            if turn.replacement:
                if not self.memory or turn.function != "AUTO":
                    raise ValueError("Нужна запись утверждения")
                marks = [t for t in source_tokens(text) if t.surface in {".", "?", "!"}]
                if (
                    len(marks) > 1
                    or marks
                    and text[marks[0].end :].strip()
                    or re.search(r"\n\s*\n", text)
                ):
                    raise ValueError("Замена требует одного фрагмента")
                if not self.memory.conversation.preview(turn.replacement, turn.speaker)[
                    "tag"
                ]:
                    raise ValueError("Нет исходного утверждения")
            tokens, count = stable_tokens(text, cursor, final)
            if self.costs.window_tokens:
                from .execution import active_run
                run = active_run.get()
                if run:
                    run.record_tokens(tokens[:count], base)
            if speech_pending:
                from .prefix_pairs import finite
                from .morphology import original_readings

                ready = tokens[:count]
                if final or any(t.surface in {".", "?", "!", ":", ";"} for t in ready):
                    anchor = (prefix.tokens or ready)[0].start if prefix.tokens or ready else 0
                    with self.costs.window((turn.source, turn.source_revision, anchor)):
                        try:
                            breaks, probes = separate((*prefix.tokens, *ready), text, turn, self.selector)
                        except Exhausted as exc:
                            paused[anchor] = exc.receipt
                            breaks, probes = (), ()
                    self.breaks[turn.source] = (breaks, probes)
                    speech_pending = False
                elif not any(finite(f) for domain in prefix.domains for f in domain):
                    count = next(
                        (
                            i + 1
                            for i, t in enumerate(ready)
                            if any(finite(f) for f in original_readings(t))
                        ),
                        count,
                    )
                else:
                    count = 0
            split = dict(breaks)
            for index, token in enumerate(tokens[:count]):
                if base + index in split and prefix.tokens:
                    advance("UTTERANCE")
                    prefix = self.new_prefix()
                    opened, closed = IncrementalSolver(), IncrementalSolver()
                    if split[base + index] > base + index:
                        continue
                if (
                    prefix.tokens
                    and not stack
                    and re.search(r"\n\s*\n", text[previous_end : token.start])
                ):
                    advance("PARAGRAPH")
                    prefix = self.new_prefix()
                    opened, closed = IncrementalSolver(), IncrementalSolver()
                previous_end = token.end
                delimit(stack, token.surface)
                if (
                    not stack
                    and token.surface in {".", "?", "!"}
                    and not internal_period(tokens, index, text)
                ):
                    if prefix.tokens:
                        marks = re.match(r"[.?!]+", text[token.start :])[0]
                        advance(
                            "?" if "?" in marks else token.surface,
                            token.start + len(marks),
                        )
                        prefix = self.new_prefix()
                        opened, closed = IncrementalSolver(), IncrementalSolver()
                    continue
                anchor = prefix.tokens[0].start if prefix.tokens else token.start
                with self.costs.window((turn.source, turn.source_revision, anchor)):
                    try:
                        prefix.append(token, evaluate=anchor not in paused)
                    except Exhausted as exc:
                        paused[anchor] = exc.receipt
                        prefix.append(token, evaluate=False)
                advance(None)
            base += count
            if count:
                cursor = tokens[count - 1].end
            if final:
                break
        if prefix.tokens:
            advance("END_OF_TEXT")
        result = tuple(steps)
        self.questions = questions
        if self.memory:
            self.memory.conversation.save(
                turn, text, result, breaks, probes, restored=restored
            )
        self.history[turn.source] = turn, text, result
        return result
