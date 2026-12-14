from itertools import product
from random import Random
from time import perf_counter
import tracemalloc

from ah.incremental.compiler import compile_prefix
from ah.incremental.constraints import TableFactor
from ah.incremental.incremental_solver import IncrementalSolver
from ah.incremental.morphology import occurrences
from ah.incremental.prefix_pairs import PrefixPairs
from ah.incremental.separators import solve


def verify(left, right, *, enumerate_limit=100):
    assert (left.exists, left.count, left.supports()) == (right.exists, right.count, right.supports())
    if left.count <= enumerate_limit:
        assert {frozenset(row.items()) for row in left.enumerate()} == {
            frozenset(row.items()) for row in right.enumerate()
        }


def oracle():
    rng = Random(114701)
    engine = IncrementalSolver()
    for _ in range(150):
        size = rng.randrange(1, 7)
        domains = {v: tuple(range(rng.randrange(1, 4))) for v in range(size)}
        model = []
        for _ in range(rng.randrange(8)):
            scope = tuple(rng.sample(list(domains), rng.randrange(min(size, 3) + 1)))
            rows = {row for row in product(*(domains[v] for v in scope)) if rng.choice((True, False))}
            model.append((scope, rows))
        factors = tuple(TableFactor(scope, rows) for scope, rows in model)
        for current in (domains, {**domains, 0: (0,)}, domains):
            actual = engine.solve(current, factors)
            verify(actual, solve(current, factors))
            expected = []
            for row in product(*current.values()):
                if all(tuple(row[v] for v in scope) in allowed for scope, allowed in model):
                    expected.append(frozenset(enumerate(row)))
            assert actual.count == len(expected)
            assert {frozenset(row.items()) for row in actual.enumerate()} == set(expected)
    print("oracle cases=150 steps=450", flush=True)


def run(steps, solver):
    totals = [0, 0, 0, 0]
    for domains, factors in steps:
        result = solver(domains, factors)
        result.supports()
        metrics = result.metrics
        values = (
            metrics.table_rows_examined, metrics.support_checks,
            metrics.factor_checks, metrics.buckets_reused,
        )
        for index, value in enumerate(values):
            totals[index] += value
    return totals


def measure(steps, solver_factory):
    solver = solver_factory()
    start = perf_counter()
    totals = run(steps, solver)
    elapsed = perf_counter() - start
    tracemalloc.start()
    try:
        run(steps, solver_factory())
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return totals, elapsed, peak / 1024


def batch_solver():
    return solve


def incremental_solver():
    return IncrementalSolver().solve


def report(label, steps):
    replay = incremental_solver()
    for domains, factors in steps:
        verify(solve(domains, factors), replay(domains, factors))
    batch, batch_time, batch_peak = measure(steps, batch_solver)
    inc, time, peak = measure(steps, incremental_solver)
    print(
        f"{label} steps={len(steps)} rows={batch[0]}/{inc[0]} "
        f"supports={batch[1]}/{inc[1]} checks={batch[2]}/{inc[2]} reuse={inc[3]} "
        f"time_ms={batch_time * 1000:.1f}/{time * 1000:.1f} peak_kib={batch_peak:.1f}/{peak:.1f}",
        flush=True,
    )


def series(size, connected):
    domains = {index: (0, 1) for index in range(size)}
    same = ((0, 0), (1, 1))
    other = ((0, 1), (1, 0))
    if connected:
        scopes = [(i, i + 1) for i in range(size - 1)]
    else:
        scopes = [(i, i + 1) for i in range(0, size, 2)]
    fixed = [TableFactor(scope, same) for scope in scopes[:-1]]
    return [(domains, (*fixed, TableFactor(scopes[-1], same if i % 2 else other))) for i in range(16)]


def language():
    texts = (
        "Иван увидел человека с дорогим биноклем.",
        "Мать любит дочь.",
        "Книгу Марии передал Иван.",
        "Зелёный карандаш художник положил на высокую полку.",
        "К хорошему врачу пришёл пациент.",
        "Рабочий открыл тяжёлую дверь ключом.",
    )
    for text in texts:
        steps = []
        prefix = PrefixPairs()
        for token in occurrences(text):
            prefix.append(token)
            compiled = compile_prefix(prefix)
            steps.append((compiled.domains, compiled.factors))
        compiled = compile_prefix(prefix, closed=True)
        steps.append((compiled.domains, compiled.factors))
        report(text, steps)


def topology_series():
    size = 128
    same = ((0, 0), (1, 1))
    partial = tuple(TableFactor((i, i + 1), same) for i in range(size - 1) if i != size // 2 - 1)
    bridge = TableFactor((size // 2 - 1, size // 2), same)
    domains = {index: (0, 1) for index in range(size)}
    report("join-split-128", [(domains, (*partial, bridge) if step % 2 else partial) for step in range(16)])


def main():
    oracle()
    for size in (128, 256, 512):
        report(f"pairs-{size}", series(size, False))
        report(f"chain-{size}", series(size, True))
    topology_series()
    language()


if __name__ == "__main__":
    main()
