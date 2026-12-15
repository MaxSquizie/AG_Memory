import json
import sys
from pathlib import Path

from ah.incremental.driver import Driver, Turn
from ah.incremental.syntax_selection import choose_dependencies
from scripts.measure_incremental_gsd import gold_trees


class Replies:
    def __init__(self, *values):
        self.values = iter(values)

    def select_probe(self, text, probe):
        return next(self.values, "?")


def check(case, rows):
    text = case["text"]
    step = Driver().process(text, Turn(case["nodeid"]))[-1]
    forest = step.syntax
    gold = [(int(r[6]), r[7]) for r in rows[: len(forest.tokens)]]
    assert [t.surface for t in forest.tokens] == [r[1] for r in rows[: len(gold)]]
    record = dict(
        id=case["nodeid"], count=forest.count, present=forest.contains(gold), trials=[]
    )

    def run(*answers):
        return choose_dependencies(
            forest, step.decision.source, text, Replies(*answers)
        )

    _, questions = run("?")
    if not questions:
        return record
    for value, effect, requests in (
        ("?", "uncertain", 1),
        ("0", "rejected", 1),
        ("bad", "invalid", 2),
    ):
        same, (probe,) = run(value, value)
        assert (
            same is forest
            and probe.effect == effect
            and len(probe.responses) == requests
        )
    site = questions[0]
    record["options"] = site.options
    record["span"] = site.span
    for i in reversed(range(1, len(site.options) + 1)):
        narrowed, probes = run("bad", str(i))
        assert len(probes[0].responses) == 2 and 0 < narrowed.count < forest.count
        assert not narrowed.contains(gold) or record["present"]
        record["trials"].append(
            dict(
                answer=i,
                count=narrowed.count,
                retained=narrowed.contains(gold),
                unique=narrowed.selected is not None,
            )
        )
    if record["present"]:
        assert sum(t["retained"] for t in record["trials"]) == 1
    return record


if __name__ == "__main__":
    selection, corpus, target = map(Path, sys.argv[1:])
    trees = dict(gold_trees(corpus))
    data = [
        check(c, trees[c["nodeid"]])
        for c in json.loads(selection.read_text())["records"]
    ]
    eligible = [r for r in data if r["trials"]]
    trials = [t for r in eligible if r["present"] for t in r["trials"]]
    totals = dict(
        sites=len(eligible),
        attempts=sum(len(r["trials"]) for r in eligible),
        eligible=len(trials),
        lost=sum(not t["retained"] for t in trials),
        unique=sum(t["unique"] for t in trials),
    )
    print(totals)
    target.write_text(
        json.dumps(dict(**totals, records=data), ensure_ascii=False, indent=1) + "\n"
    )
