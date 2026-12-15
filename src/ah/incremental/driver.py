import re
from dataclasses import dataclass, replace

from ah.russian_grammar.parser import Occurrence
from ah.russian_grammar.prepositions import TOKEN

from .dialogue import Turn
from .ellipsis import recover
from .groups import delimit
from .frontier import Decision, evaluate
from .incremental_solver import IncrementalSolver
from .prefix_pairs import PrefixPairs
from .separators import SolverMetrics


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

        def advance(boundary):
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
                )
            )
            if decision.query:
                questions[decision.source] = decision.query
            if decision.answer and decision.admissible and not self.require_commit:
                item, _ = decision.answer
                questions[item.turn.source, *item.span] = replace(
                    item, state="ANSWERED", answers=(*item.answers, decision.source)
                )

        previous_end = 0
        stack=[]
        matches=tuple(TOKEN.finditer(text))
        for index,match in enumerate(matches):
            if prefix.tokens and not stack and re.search(r"\n[ \t\r]*\n", text[previous_end : match.start()]):
                advance("PARAGRAPH")
                prefix = PrefixPairs()
                opened, closed = IncrementalSolver(), IncrementalSolver()
            previous_end = match.end()
            delimit(stack,match[0])
            initial=(match[0]=="." and prefix.tokens and len(prefix.tokens[-1].surface)==1 and prefix.tokens[-1].surface.isupper() and index+1<len(matches) and matches[index+1][0][0].isupper() and not re.search(r"\n\s*\n",text[match.end():matches[index+1].start()]))
            if not stack and not initial and match[0] in {".", "?", "!"}:
                if prefix.tokens:
                    marks = re.match(r"[.?!]+", text[match.start() :])[0]
                    advance("?" if "?" in marks else match[0])
                    prefix = PrefixPairs()
                    opened, closed = IncrementalSolver(), IncrementalSolver()
                continue
            prefix.append(Occurrence(match[0], match.start(), match.end()))
            advance(None)
        if prefix.tokens:
            advance("END_OF_TEXT")
        result = tuple(steps)
        self.questions = questions
        self.history[turn.source] = turn, text, result
        return result
