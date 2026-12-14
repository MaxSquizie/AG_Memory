from collections import defaultdict
from functools import cache
from itertools import combinations, product

from ah.incremental.constraints import TableFactor
from ah.incremental.propagation import propagate
from ah.incremental.separators import solve


def matching(domains):
    users = defaultdict(list)
    for variable, slots in domains.items():
        for slot in slots:
            users[slot].append(variable)
    neighbors = {pair for variables in users.values() for pair in combinations(variables, 2)}
    factors = tuple(
        TableFactor((a, b), ((x, y) for x, y in product(domains[a], domains[b]) if x != y))
        for a, b in sorted(neighbors)
    )
    return factors


def grid(height, width):
    domains = {}
    for i, j in product(range(height), range(width)):
        if (i + j) % 2 == 0:
            domains[i, j] = tuple(
                r * width + c for r, c in ((i-1, j), (i+1, j), (i, j-1), (i, j+1))
                if 0 <= r < height and 0 <= c < width
            )
    rows = tuple(domains.values())

    @cache
    def visit(index, used):
        if index == len(rows):
            return 1
        return sum(visit(index + 1, used | 1 << slot) for slot in rows[index] if not used & (1 << slot))

    expected = visit(0, 0)
    visit.cache_clear()
    return domains, expected


def check():
    for n in (4, 8, 16, 32, 68, 128, 256, 512, 1024):
        domains = {i: (i, i + 1, n + 1 + i) for i in range(n)}
        a, b = 1, 0
        for _ in range(n):
            a, b = 2*a + b, a + b
        result = solve(domains, matching(domains))
        assert result.count == a + b and result.metrics.induced_width == 1
        assert result.metrics.table_rows_examined == 9*n - 6
        assert result.supports() == {i: frozenset(values) for i, values in domains.items()}
    for h, w in ((2, 4), (2, 8), (2, 12), (4, 4), (4, 6), (4, 8), (6, 6)):
        domains, expected = grid(h, w)
        result = solve(domains, matching(domains))
        assert result.count == expected
        print(h, w, expected, result.metrics.induced_width, result.metrics.table_rows_examined)
    pairs = {i: (2*(i//2), 2*(i//2)+1) for i in range(136)}
    assert solve(pairs, matching(pairs)).count == 2**68
    star = {i: (i,) for i in range(1025)}
    assert solve(star, [TableFactor((0, i), [(0, i)]) for i in range(1, 1025)]).count == 1
    assert solve({i: (0, 1) for i in range(1024)}).count == 2**1024
    hall = {i: (0, 1) for i in range(3)}
    factors = matching(hall)
    reduced = hall.copy()
    assert propagate(reduced, factors)[0] and reduced == hall
    assert not solve(hall, factors).exists
    print("9 chains, 7 grids, 68 pairs, star, independent variables, Hall conflict passed")


if __name__ == "__main__":
    check()
