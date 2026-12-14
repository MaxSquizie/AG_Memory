from dataclasses import dataclass, replace
import re

from ah.russian_grammar.parser import Occurrence
from ah.russian_grammar.prepositions import TOKEN

from .dialogue import Turn
from .frontier import Decision, evaluate
from .incremental_solver import IncrementalSolver
from .prefix_pairs import PrefixPairs


@dataclass(frozen=True, slots=True)
class Step:
    tokens: tuple[Occurrence, ...]
    boundary: str | None
    decision: Decision
    event_point: int | None = None
    discourse_scope: str = "default"


class Driver:
    def __init__(self, selector=None):
        self.selector = selector
        self.questions = {}
        self.history = {}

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
            decision = evaluate(prefix, opened, closed, turn, text, questions.values(),
                                self.selector, boundary=boundary)
            steps.append(Step(prefix.tokens, boundary, decision, turn.event_point, turn.scope))
            if decision.query:
                questions[decision.source] = decision.query
            if decision.answer and decision.admissible:
                item, _ = decision.answer
                questions[item.turn.source, *item.span] = replace(
                    item, state="ANSWERED", answers=(*item.answers, decision.source)
                )

        previous_end = 0
        for match in TOKEN.finditer(text):
            if prefix.tokens and re.search(r"\n[ \t\r]*\n", text[previous_end:match.start()]):
                advance("PARAGRAPH")
                prefix = PrefixPairs()
                opened, closed = IncrementalSolver(), IncrementalSolver()
            previous_end = match.end()
            if match[0] in {".", "?", "!"}:
                if prefix.tokens:
                    marks = re.match(r"[.?!]+", text[match.start():])[0]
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
