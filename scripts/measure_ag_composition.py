import json
import sys
from pathlib import Path
from ah.incremental.driver import Driver, Turn

cases = [
    ("Если Евгений сделает ALSAI, мир познает AGI", "IMPLIES", "independent operands"),
    ("Я обычно всегда с какой-то целью иду", "distinct modifiers", "dropped qualifier"),
    ("Я бы в книжный сходил", "conditional, unnamed destination", "actual visit"),
    (
        "Я бы сходил в магазин, но не хочу тратить деньги.",
        "contrast, negated attitude",
        "purchase",
    ),
    ("Я не хочу тратить деньги", "outer negation", "expense"),
    ("Я хочу не тратить деньги", "inner negation", "absence of expense"),
    ("На набережной куча раз был", "unconfirmed correction", "silent correction"),
    ("На набережной кучу раз был", "measure", "exact count"),
    ("Иван спит. Мария работает.", "independent", "causality"),
    (
        "Я бы в книжный сходил, но что-то не хочется деньги тратить.",
        "contrast",
        "actual visit",
    ),
    (
        "Я обычно всегда с какой-то целью иду, я бы в книжный сходил, но чето не хочется деньги тратить",
        "uncertain boundary",
        "invented subject",
    ),
    (
        "Я обычно всегда с какой-то целью иду, я бы в книжный сходил.",
        "uncertain boundary",
        "actual visit",
    ),
]


def measure():
    for i, (text, expected, forbidden) in enumerate(cases):
        for s in Driver().process(text, Turn(str(i), "a", "b")):
            if s.boundary:
                d = s.decision
                yield dict(
                    text=text,
                    expected=expected,
                    forbidden=forbidden,
                    span=d.source[1:],
                    trees=s.syntax.count,
                    admitted=d.admissible,
                    issues=[x.subcode or x.code for x in d.issues],
                    options=[p.options for p in d.probes],
                )


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(
        json.dumps(list(measure()), ensure_ascii=False, indent=1) + "\n"
    )
