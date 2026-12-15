import re
from dataclasses import dataclass, replace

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


class Driver:
    def __init__(self, selector=None, *, require_commit=False):
        self.require_commit = require_commit
        self.selector = selector
        self.questions = {}
        self.history = {}

    def settle_answer(self, decision, applied):
        original, _ = decision.answer
        key = original.turn.source, *original.span
        current = self.questions[key]
        if applied == (decision.source in current.answers):
            return
        answers = tuple(a for a in current.answers if a != decision.source)
        if applied:
            answers = (*answers, decision.source)
        self.questions[key] = replace(current, state="ANSWERED" if answers else "OPEN", answers=answers)

    def process(self, text: str, turn: Turn) -> tuple[Step, ...]:
        if not turn.source or not text.strip():
            raise ValueError("Source and text required")
        if turn.source in self.history:
            prior, original, steps = self.history[turn.source]
            if prior != turn or original != text:
                raise ValueError("Source revision conflict")
            return steps
        steps = []
        questions = dict(self.questions)
        prefix = PrefixPairs()
        opened, closed = IncrementalSolver(), IncrementalSolver()

        forest = None

        def advance(boundary):
            nonlocal forest
            decision = evaluate(
                prefix, opened, closed, turn, text, questions.values(), self.selector, boundary=boundary
            )
            if (
                boundary
                and boundary != "?"
                and not decision.complete
                and not any(i.code == "NO_FRAME" for i in decision.issues)
            ):
                previous = [s for _, _, group in self.history.values() for s in group if s.boundary]
                decision = recover(prefix, decision, turn, text, (*previous, *steps), self.selector)
            view = syntax_tokens(prefix.tokens)
            if forest is None or view != forest.tokens:
                forest = Forest(view, forest)
            if boundary and boundary != "?" and view == prefix.tokens:
                decision, forest = short_projection(forest, decision, text, self.selector)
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
                )
            )
            if boundary:
                forest = None
            if decision.query:
                questions[decision.source] = decision.query
            if decision.answer and decision.admissible and not self.require_commit:
                item, _ = decision.answer
                questions[item.turn.source, *item.span] = replace(
                    item, state="ANSWERED", answers=(*item.answers, decision.source)
                )

        previous_end = 0
        stack = []
        tokens = source_tokens(text)
        for index, token in enumerate(tokens):
            if prefix.tokens and not stack and re.search(r"\n\s*\n", text[previous_end : token.start]):
                advance("PARAGRAPH")
                prefix = PrefixPairs()
                opened, closed = IncrementalSolver(), IncrementalSolver()
            previous_end = token.end
            delimit(stack, token.surface)
            if not stack and token.surface in {".", "?", "!"} and not internal_period(tokens, index, text):
                if prefix.tokens:
                    marks = re.match(r"[.?!]+", text[token.start :])[0]
                    advance("?" if "?" in marks else token.surface)
                    prefix = PrefixPairs()
                    opened, closed = IncrementalSolver(), IncrementalSolver()
                continue
            prefix.append(token)
            advance(None)
        if prefix.tokens:
            advance("END_OF_TEXT")
        result = tuple(steps)
        self.questions = questions
        self.history[turn.source] = turn, text, result
        return result
