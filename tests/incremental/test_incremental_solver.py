from itertools import product

from ah.incremental.compiler import compile_prefix
from ah.incremental.constraints import TableFactor
from ah.incremental.incremental_solver import IncrementalSolver
from ah.incremental.morphology import occurrences
from ah.incremental.prefix_pairs import PrefixPairs
from ah.incremental.separators import solve


def verify(result, expected):
    assert result.exists == bool(expected)
    assert result.count == len(expected)
    assert {frozenset(row.items()) for row in result.enumerate()} == expected
    expected_support = {}
    for row in expected:
        for variable, value in row:
            expected_support.setdefault(variable, set()).add(value)
    assert result.supports() == expected_support


def test_incremental_reuses_only_unchanged_components_and_restores_support():
    same = ((0, 0), (1, 1))
    different = ((0, 1), (1, 0))
    domains = {variable: (0, 1) for variable in "abcde"}
    disjoint = [(("a", "b"), same), (("c", "d"), different)]
    merged = [*disjoint, (("b", "c"), same)]
    contradictory = [*merged, (("a", "d"), same)]
    steps = (
        (domains, disjoint, 0, 3),
        ({**domains, "a": (1,)}, disjoint, 2, 1),
        (domains, disjoint, 2, 1),
        (domains, merged, 1, 1),
        (domains, contradictory, 1, 1),
        (domains, merged, 1, 1),
        (domains, disjoint, 1, 2),
        (domains, disjoint, 3, 0),
        ({**domains, "f": (0, 1)}, disjoint, 3, 1),
    )
    incremental = IncrementalSolver()
    for current, constraints, reused, computed in steps:
        factors = tuple(TableFactor(scope, rows) for scope, rows in constraints)
        expected = set()
        for values in product(*current.values()):
            assignment = dict(zip(current, values))
            if all(tuple(assignment[name] for name in scope) in rows for scope, rows in constraints):
                expected.add(frozenset(assignment.items()))
        result = incremental.solve(current, factors)
        verify(result, expected)
        verify(solve(current, factors), expected)
        assert result.metrics.components_reused == reused
        assert result.metrics.components_solved == computed
        if not computed:
            assert result.metrics.support_checks == result.metrics.table_rows_examined == 0


def test_incremental_does_not_cache_unversioned_mutable_factors():
    class Choice(TableFactor):
        desired = 0

        def supports(self, domains):
            return self.desired in domains["x"]

    factor = Choice(("x",), ((0,), (1,)))
    solver = IncrementalSolver()
    domains = {"x": (0, 1)}
    assert solver.solve(domains, (factor,)).supports() == {"x": {0}}
    factor.desired = 1
    assert solver.solve(domains, (factor,)).supports() == {"x": {1}}


def test_changed_connected_chain_reuses_only_messages_with_equal_inputs():
    domains = {index: (0, 1) for index in range(7)}
    same = ((0, 0), (1, 1))
    different = ((0, 1), (1, 0))
    solver = IncrementalSolver()
    for step, last in enumerate((same, different, same)):
        factors = [TableFactor((index, index + 1), same if index < 5 else last) for index in range(6)]
        result = solver.solve(domains, factors)
        expected = {
            frozenset(enumerate((left,) * 6 + (right,)))
            for left, right in last
        }
        verify(result, expected)
        assert result.metrics.components_solved == 1
        if step:
            batch = solve(domains, factors)
            assert 0 < result.metrics.buckets_reused < len(domains)
            assert result.metrics.table_rows_examined < batch.metrics.table_rows_examined
            assert result.metrics.support_checks < batch.metrics.support_checks


def test_equal_forward_message_keeps_updated_witnesses():
    domains = {index: (0, 1, 2) for index in range(6)}
    same = ((0, 0), (1, 1), (2, 2))
    changed = ((0, 1), (1, 0), (1, 2))
    tail = tuple(TableFactor((i, i + 1), same) for i in range(1, len(domains) - 1))
    engine = IncrementalSolver()
    initial = engine.solve(domains, (TableFactor((0, 1), same), *tail))
    revised = engine.solve(domains, (TableFactor((0, 1), changed), *tail))
    verify(revised, {frozenset(enumerate((left,) + (right,) * 5)) for left, right in changed})
    verify(initial, {frozenset(enumerate((value,) * 6)) for value in domains[0]})
    assert revised.metrics.buckets_built == revised.metrics.messages_unchanged == 1
    assert revised.metrics.buckets_reused == len(domains) - 1
    assert revised.metrics.decomposition_variables == 0
    assert revised.metrics.decompositions_reused == 1


def test_compiled_prefix_replays_open_closed_and_revised_domains():
    prefix = PrefixPairs()
    solver = IncrementalSolver()
    tokens = occurrences("Мать увидела дочь с биноклем.")
    for token in tokens:
        prefix.append(token)
        compiled = compile_prefix(prefix)
        batch = compiled.solve()
        verify(compiled.solve(solver), {frozenset(row.items()) for row in batch.enumerate()})
    for closed in (True, False, True):
        compiled = compile_prefix(prefix, closed=closed)
        batch = compiled.solve()
        verify(compiled.solve(solver), {frozenset(row.items()) for row in batch.enumerate()})
    original = prefix.domains[0]
    for domain in ((), original):
        prefix.replace_readings(0, domain)
        compiled = compile_prefix(prefix, closed=True)
        batch = compiled.solve()
        verify(compiled.solve(solver), {frozenset(row.items()) for row in batch.enumerate()})
    assert compiled.solve(solver).metrics.components_reused > 0
