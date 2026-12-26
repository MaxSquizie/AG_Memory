from collections import Counter
from itertools import product
from random import Random

import pytest

from ah.incremental import morphology
from ah.incremental.compiler import compile_prefix
from ah.incremental.constraints import TableFactor
from ah.incremental.costs import Costs
from ah.incremental.driver import Driver, Turn
from ah.incremental.expectations import open_expectations
from ah.incremental.incremental_solver import IncrementalSolver
from ah.incremental.morphology import occurrences
from ah.incremental.prefix_pairs import PrefixPairs
from ah.incremental.probes import best_site, restrict, sites
from ah.incremental.separators import solve


class Uncertain:
    def select_probe(self, text, probe):
        return "?"


def run(text):
    costs = Costs(dict.fromkeys(("features", "solver", "structure"), 30000))
    steps = Driver(Uncertain(), costs=costs).process(text, Turn("sample"))
    assert not costs.stops
    return steps


def test_identifiers_and_resolved_names_never_trigger_recovery(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected spelling search")

    morphology._readings.cache_clear()
    monkeypatch.setattr(morphology, "indexed_candidates", forbidden)
    for text in (
        "Число n называется модулем сравнения.",
        "Он читает ALSAI.",
        "Иван читает ги.",
    ):
        steps = run(text)
        assert not any(f.correction for s in steps for d in s.domains for f in d)
    assert len(run("Число n называется модулем сравнения.")[-1].domains[1]) == 1


@pytest.mark.parametrize(
    "text,ambiguous,expected",
    [
        ("Он пинимает задачу.", True, {"принимает", "понимает"}),
        ("Он чтает книгу.", False, {"читает"}),
    ],
)
def test_spelling_after_original_analysis(text, ambiguous, expected):
    *prefix, final = run(text)
    assert (
        (prefix[-1].decision.readings > 1)
        if ambiguous
        else not prefix[-1].decision.readings
    )
    assert not any(f.correction for s in prefix for d in s.domains for f in d)
    assert set(prefix[-1].domains[1]) <= set(final.domains[1])
    (probe,) = final.decision.probes
    assert probe.slot == "spelling"
    assert expected <= {option.split(" → ")[0] for option in probe.options}
    assert not final.decision.admissible


def test_witness_invalidated_on_domain_change():
    prefix = PrefixPairs()
    engine = IncrementalSolver()
    for token in occurrences("у окна"):
        prefix.append(token)
    open_expectations(prefix, engine)
    assert prefix.witnesses
    prefix.replace_readings(1, tuple(f for f in prefix.domains[1] if f.case != "gent"))
    assert not prefix.witnesses
    assert any(e.token == 0 for e in open_expectations(prefix, engine)[1])


@pytest.mark.parametrize(
    "text",
    [
        "В литературе близким по значению является бестселлер.",
        "С запада к храму примыкала трапезная часть с колокольней.",
        "В постоянной памяти игре требуется всего 80 КБ свободного места.",
    ],
)
def test_probe_ranking_matches_independent_restricted_solves(text):
    step = run(text)[-1]
    assert step.decision.probes
    prefix = PrefixPairs()
    for token, domain in zip(step.tokens, step.domains, strict=True):
        prefix.append(token, domain)
    compiled = compile_prefix(prefix, closed=True)
    solution = compiled.solve()
    supports = solution.supports()
    candidates = list(sites(prefix.tokens, supports))
    cost = min((item[0], len(item[-1])) for item in candidates)
    tied = [item for item in candidates if (item[0], len(item[-1])) == cost]

    def worst(item):
        return max(
            restrict(compiled, item[1], group).solve().count
            for group in item[-1].values()
        )

    assert best_site(prefix.tokens, compiled, supports, solution) == min(
        tied, key=worst
    )


def test_counts_and_joins_against_exhaustive_search():
    rng = Random(31)
    engine = IncrementalSolver()
    domains = dict.fromkeys("abcde", (0, 1, 2)) | {"fixed": (1,)}
    for _ in range(35):
        rows = {
            scope: {
                values
                for values in product(*(domains[k] for k in scope))
                if rng.random() < 0.6
            }
            for scope in (("a", "b", "c"), ("b", "d"), ("a", "d"), ("fixed", "c"))
        }
        factors = [TableFactor(scope, allowed) for scope, allowed in rows.items()]
        expected = []
        for values in product(*domains.values()):
            row = dict(zip(domains, values, strict=True))
            if all(
                tuple(row[k] for k in scope) in allowed
                for scope, allowed in rows.items()
            ):
                expected.append(row)
        counts = (
            {k: Counter(row[k] for row in expected) for k in domains}
            if expected
            else {}
        )
        for result in (solve(domains, factors), engine.solve(domains, factors)):
            assert result.count == len(expected)
            assert result.value_counts(domains) == counts
            assert {tuple(row[k] for k in domains) for row in result.enumerate()} == {
                tuple(row.values()) for row in expected
            }


@pytest.mark.parametrize(
    "text,positions",
    [
        ("Нуу, я работаю.", [0]),
        ("Я нууу работаю.", [1]),
        ("Он типа читает книгу.", [1]),
        ("Он ги ги читает книгу.", [1, 2]),
    ],
)
def test_discourse_preserves_addresses_and_requires_selection(text, positions):
    class Confirm:
        def select_probe(self, context, probe):
            return "1" if probe.slot == "detached" else "?"

    unknown = run(text)[-1].decision
    assert not unknown.admissible and unknown.probes[0].slot == "detached"
    step = Driver(Confirm()).process(text, Turn("s"))[-1]
    assert step.decision.admissible
    assert [
        a.dependent for a in step.decision.reading.arcs if a.label == "discourse"
    ] == positions
    assert all(text[t.start : t.end] == t.surface for t in step.tokens)
    assert not any(f.correction for f in step.decision.reading.morphology)


def test_isolated_interjections_do_not_create_a_fact():
    step = run("ги ги")[-1]
    assert not step.decision.admissible and not step.decision.issues
    assert step.decision.regions[0].kind == "discourse"
    assert step.decision.regions[0].members == (0, 1)
    assert [len(d) for d in step.domains] == [1, 1]


def test_short_names_and_ordinary_nouns_are_not_fillers():
    for text in (
        "Я встретил Ги.",
        "Машина такого типа работает.",
        "ГИ, я работаю.",
        "Число n называется модулем сравнения.",
    ):
        d = run(text)[-1].decision
        assert not any(p.slot == "detached" for p in d.probes)
        assert not any(region.kind == "discourse" for region in d.regions)
    assert run("Я встретил Ги.")[-1].decision.admissible


def test_explicit_input_editing_still_offers_typo_corrections():
    from ah.incremental.speech import proposals

    edits = proposals("Он пинимает задачу.")
    assert {"Он понимает задачу.", "Он принимает задачу."} <= edits.keys()
