import json
import sys
from pathlib import Path
from time import perf_counter

from ah.incremental.driver import Driver, Turn
from ah.incremental.syntax import Forest
from ah.incremental.compiler import compile_prefix
from ah.incremental.prefix_pairs import PrefixPairs
from ah.incremental.expectations import pending, open_expectations
from ah.incremental.incremental_solver import IncrementalSolver


def check(text, key):
    t = perf_counter()
    steps = Driver().process(text, Turn(key))
    runtime = perf_counter() - t
    count = reused = states = full = batch = incremental = 0
    prefix = PrefixPairs()
    engine = IncrementalSolver()
    for step in steps:
        if step.boundary:
            prefix = PrefixPairs()
            engine = IncrementalSolver()
            continue
        prefix.append(step.tokens[-1])
        forest = step.syntax
        other = Forest(step.syntax_tokens)
        batch += other.checks
        incremental += forest.checks
        assert forest.links == other.links
        assert (forest.count, forest.options, forest.local, forest.paths, set(forest.tops)) == (
            other.count,
            other.options,
            other.local,
            other.paths,
            set(other.tops),
        ), (key, count)
        assert open_expectations(prefix, engine) == open_expectations(prefix, IncrementalSolver())
        if len(prefix.tokens) <= 4:
            solution = compile_prefix(prefix).solve()
            assert open_expectations(prefix, engine) == (
                solution.exists,
                tuple(pending(prefix, solution.supports())),
            )
            full += 1
        reused += forest.reused
        states += forest.states
        count += 1
    return dict(
        id=key,
        batch=batch,
        incremental=incremental,
        prefixes=count,
        open_oracle=full,
        reused_spans=reused,
        states=states,
        seconds=round(runtime, 5),
    )


if __name__ == "__main__":
    selection, target = map(Path, sys.argv[1:])
    records = [check(c["text"], c["nodeid"]) for c in json.loads(selection.read_text())["records"]]
    report = {
        k: sum(r[k] for r in records)
        for k in ("batch", "incremental", "prefixes", "open_oracle", "reused_spans", "states", "seconds")
    }
    print(report)
    target.write_text(json.dumps(dict(**report, records=records), indent=2) + "\n")
