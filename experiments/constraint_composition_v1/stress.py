from time import perf_counter
from core import Chart, Slot, domains
from span import SpanChart


def star(n):
    return [(('V', (), tuple(Slot(0, f'r{i}', f'X{i}') for i in range(1, n+1))),)] + [( (f'X{i}', (), ()), ) for i in range(1,n+1)]


def ambiguous():
    return [(('NP', domains(case=['nom']), ()),),
            (('V', (), (Slot(1, 'subject', 'NP', domains(case=['nom'])), Slot(1, 'object', 'NP', domains(case=['acc'])), Slot(1, 'instrument', 'PP', required=False))),),
            (('NP', domains(case=['acc']), (Slot(2, 'attribute', 'PP', required=False),)),),
            (('PP', (), (Slot(3, 'complement', 'NP', domains(case=['ins'])),)),),
            (('NP', domains(case=['ins']), ()),)]


def packed_ambiguity():
    return [('V', (), (Slot(0, 'first', 'NP'), Slot(0, 'second', 'NP'))),], [('NP', (), ()),], [('NP', (), ()),]


def crossing():
    return [(('V', (), (Slot(0,'first','A'), Slot(0,'second','B'))),),
            (('A', (), (Slot(1,'third','C'),)),),
            (('B', (), ()),), (('C', (), ()),)]


def mixed():
    return [('V', (), (Slot(0,'first','A'), Slot(0,'second','B'))),], [('A', (), (Slot(1,'third','C',required=False),)),], [('B', (), (Slot(2,'third','C',required=False),)),], [('C', (), ()),]


def run(parser, data, budget=100_000):
    t = perf_counter()
    c = parser(budget)
    for i, variants in enumerate(data):
        c.begin_token(i)
        for kind, features, slots in variants:
            c.introduce(i, kind, features, slots)
        c.finish_token(i)
        c.saturate()
        if c.exhausted:
            break
    else:
        c.end_input()
    status, readings = c.seal('V')
    return dict(nodes=len(c.items), edges=sum(map(len,c.edges.values())), work=c.work, status=status,
                readings=len(readings), seconds=round(perf_counter()-t, 4)), readings


if __name__ == '__main__':
    for name, data in [(f'star-{n}',star(n)) for n in (4,8,12,68)] + [('ambiguous',ambiguous()),('packed-ambiguity',packed_ambiguity()),('crossing',crossing()),('mixed',mixed())]:
        a, x = run(Chart,data)
        b, y = run(SpanChart,data)
        print(name, a, b, 'equal:', x == y if x and y else 'not established' if not x else False)
