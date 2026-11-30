from time import perf_counter
from core import Chart, Slot


def run(n, budget=100_000):
    start = perf_counter()
    c = Chart(budget)
    c.introduce(0, 'V', slots=tuple(Slot(0, f'r{i}', f'X{i}') for i in range(1, n + 1)))
    for i in range(1, n + 1):
        c.introduce(i, f'X{i}')
        c.saturate()
        if c.exhausted:
            break
    status, roots = c.seal('V', boundary_verified=len(c.tokens) == n + 1, model_complete=True)
    return dict(slots=n, nodes=len(c.items), edges=sum(map(len,c.edges.values())), work=c.work,
                exhausted=c.exhausted, status=status, seconds=round(perf_counter()-start, 3))


if __name__ == '__main__':
    for n in (4, 8, 12, 68):
        print(run(n))
