from gc import collect
from itertools import product
from random import Random
from statistics import median
from time import perf_counter
import tracemalloc

from ah.incremental.compiler import compile_prefix
from ah.incremental.constraints import TableFactor, factor_key
from ah.incremental.incremental_solver import IncrementalSolver
from ah.incremental.morphology import occurrences
from ah.incremental.prefix_pairs import PrefixPairs
from ah.incremental.separators import solve


def relation(solution):
    return solution._fixed, {
        bucket.variable: (bucket.separator, bucket.rows, bucket.message.counts)
        for bucket in solution._buckets
    }


def verify(left, right, *, enumerate_limit=100):
    assert (left.exists, left.count, left.supports()) == (right.exists, right.count, right.supports())
    assert relation(left) == relation(right)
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
    statistics = dict.fromkeys(("rows", "supports", "checks", "reuse", "built", "equal", "decomp", "plans"), 0)
    width = 0
    for domains, factors in steps:
        result = solver(domains, factors)
        result.supports()
        metrics = result.metrics
        values = (
            metrics.table_rows_examined, metrics.support_checks,
            metrics.factor_checks, metrics.buckets_reused,
            metrics.buckets_built, getattr(metrics, "messages_unchanged", 0),
            getattr(metrics, "decomposition_variables", 0),
            getattr(metrics, "decompositions_reused", 0),
        )
        for key, value in zip(statistics, values, strict=True):
            statistics[key] += value
        width = max(width, metrics.induced_width)
    return statistics | {"width": width}


def measure(steps, solver_factory):
    elapsed = []
    for _ in range(5):
        solver = solver_factory()
        start = perf_counter()
        totals = run(steps, solver)
        elapsed.append(perf_counter() - start)
    peaks = []
    for _ in range(3):
        collect()
        tracemalloc.start()
        try:
            run(steps, solver_factory())
            peaks.append(tracemalloc.get_traced_memory()[1])
        finally:
            tracemalloc.stop()
    return totals, median(elapsed), median(peaks) / 1024


def batch_solver():
    return solve


def incremental_solver():
    return IncrementalSolver().solve


def report(label, steps):
    replay = incremental_solver()
    before = set()
    added = removed = 0
    for domains, factors in steps:
        verify(solve(domains, factors), replay(domains, factors))
        after = {factor_key(factor) for factor in factors}
        added += len(after - before)
        removed += len(before - after)
        before = after
    batch, batch_time, batch_peak = measure(steps, batch_solver)
    inc, time, peak = measure(steps, incremental_solver)
    print(
        f"{label} steps={len(steps)} width={batch['width']} factors=+{added}/-{removed} "
        f"rows={batch['rows']}/{inc['rows']} supports={batch['supports']}/{inc['supports']} "
        f"checks={batch['checks']}/{inc['checks']} buckets={inc['built']}/{inc['reuse']} "
        f"equal={inc['equal']} decomp={inc['decomp']} plans={inc['plans']} "
        f"time_ms={batch_time * 1000:.1f}/{time * 1000:.1f} peak_kib={batch_peak:.1f}/{peak:.1f}",
        flush=True,
    )


def series(size, connected, *, near_start=False):
    domains = {index: (0, 1) for index in range(size)}
    same = ((0, 0), (1, 1))
    other = ((0, 1), (1, 0))
    if connected:
        scopes = [(i, i + 1) for i in range(size - 1)]
    else:
        scopes = [(i, i + 1) for i in range(0, size, 2)]
    changing = 0 if near_start else len(scopes) - 1
    fixed = tuple(TableFactor(scope, same) for scope in scopes)
    return [
        (domains, (*fixed[:changing], TableFactor(scopes[changing], same if step % 2 else other),
                   *fixed[changing + 1:]))
        for step in range(16)
    ]


def language():
    print("pipeline mode pairs reading_pairs rows supports checks median_ms peak_kib", flush=True)
    texts = (
        "Иван увидел человека с дорогим биноклем.",
        "Мать любит дочь.",
        "Книгу Марии передал Иван.",
        "Зелёный карандаш художник положил на высокую полку.",
        "К хорошему врачу пришёл пациент.",
        "Рабочий открыл тяжёлую дверь ключом.",
        "Маленькая девочка быстро открыла окно.",
        "Старый учитель читал интересную книгу.",
        "На столе лежала красная папка.",
        "Сестра подарила брату новый велосипед.",
        "Вчера охотник заметил следы волка.",
        "Летом дети часто играли в саду.",
    )
    for text in texts:
        tokens = occurrences(text)
        cold = list(stream(tokens, False))
        warm = list(stream(tokens, True))
        for (d1, f1), (d2, f2) in zip(cold, warm, strict=True):
            assert d1 == d2 and list(map(factor_key, f1)) == list(map(factor_key, f2))
        report(text, warm)
        for mode in ("batch", "pairs", "incremental"):
            times = []
            peaks = []
            for _ in range(5):
                start = perf_counter()
                totals = pipeline(tokens, mode)
                times.append(perf_counter() - start)
            for _ in range(3):
                collect()
                tracemalloc.start()
                try:
                    assert totals == pipeline(tokens, mode)
                    peaks.append(tracemalloc.get_traced_memory()[1])
                finally:
                    tracemalloc.stop()
            print(mode, *totals, round(median(times)*1000, 3), round(median(peaks)/1024, 2), flush=True)


def stream(tokens, reuse, stats=None):
    prefix = PrefixPairs()
    for end, token in enumerate(tokens, 1):
        if not reuse:
            prefix = PrefixPairs()
            for previous in tokens[:end-1]:
                prefix.append(previous)
        prefix.append(token)
        if stats is not None and (not reuse or end == len(tokens)):
            stats[0] += prefix.pair_checks
            stats[1] += prefix.reading_checks
        compiled = compile_prefix(prefix)
        yield compiled.domains, compiled.factors
    compiled = compile_prefix(prefix, closed=True)
    yield compiled.domains, compiled.factors


def pipeline(tokens, mode):
    stats = [0, 0]
    solver = incremental_solver() if mode == "incremental" else solve
    totals = run(stream(tokens, mode != "batch", stats), solver)
    return *stats, totals["rows"], totals["supports"], totals["checks"]


def retention():
    for size in (128, 256, 512):
        engine = IncrementalSolver()
        steps = series(size, True, near_start=True)
        samples = []
        tracemalloc.start()
        try:
            for index in range(129):
                engine.solve(*steps[index % len(steps)])
                if index in (0, 16, 64, 128):
                    collect()
                    samples.append(round(tracemalloc.get_traced_memory()[0]/1024, 1))
            print("retained_kib", size, *samples, flush=True)
        finally:
            tracemalloc.stop()


def topology_series():
    size = 128
    same = ((0, 0), (1, 1))
    partial = tuple(TableFactor((i, i + 1), same) for i in range(size - 1) if i != size // 2 - 1)
    bridge = TableFactor((size // 2 - 1, size // 2), same)
    domains = {index: (0, 1) for index in range(size)}
    report("join-split-128", [(domains, (*partial, bridge) if step % 2 else partial) for step in range(16)])


def width_series(size):
    scopes = []
    for row in range(size):
        for col in range(size):
            vertex = row * size + col
            if col + 1 < size:
                scopes.append((vertex, vertex + 1))
            if row + 1 < size:
                scopes.append((vertex, vertex + size))
    allowed = ((0, 0), (0, 1), (1, 0))
    alternative = ((0, 0), (0, 1), (1, 1))
    domains = {v: (0, 1) for v in range(size * size)}
    tail = tuple(TableFactor(scope, allowed) for scope in scopes[1:])
    report(f"grid-{size}x{size}", [
        (domains, (TableFactor(scopes[0], alternative if step % 2 else allowed), *tail))
        for step in range(8)
    ])


def main():
    oracle()
    for size in (128, 256, 512):
        report(f"pairs-{size}", series(size, False))
        report(f"chain-{size}", series(size, True))
        report(f"chain-first-{size}", series(size, True, near_start=True))
    topology_series()
    for size in (2, 4, 6):
        width_series(size)
    language()
    retention()


if __name__ == "__main__":
    main()
