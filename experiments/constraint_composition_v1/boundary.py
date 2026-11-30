from dataclasses import dataclass


@dataclass(frozen=True)
class Reading:
    facts: tuple
    links: frozenset


class ExtractionLimit(Exception):
    pass


class InputState:
    def __init__(self):
        self.tokens = set()
        self.closed = set()
        self.produced = set()
        self.ended = False

    def begin_token(self, token):
        if self.ended or token != len(self.tokens):
            raise ValueError('invalid token address or end of input')
        self.tokens.add(token)

    def accept(self, token):
        if token not in self.tokens or token in self.closed:
            raise ValueError('lexical domain not open')
        self.produced.add(token)

    def finish_token(self, token):
        if token not in self.tokens or token in self.closed:
            raise ValueError('lexical domain not open')
        self.closed.add(token)

    def end_input(self):
        self.ended = True

    def ready(self):
        return self.ended and self.tokens == self.closed == self.produced


def classify(readings):
    if not readings:
        return 'UNRESOLVED', frozenset()
    return ('FRAGMENT_UNIQUE' if len(readings) == 1 else 'FRAGMENT_AMBIGUOUS', frozenset(readings))
