import random
import pytest
from core import Chart, Slot, domains, unify
from boundary import Reading
from span import SpanChart
from stress import run, star, ambiguous, packed_ambiguity, crossing, mixed


PARSERS = (Chart, SpanChart)


def load(parser, data, budget=100_000):
    c = parser(budget)
    for i, variants in enumerate(data):
        c.begin_token(i)
        for kind, features, slots in variants:
            c.introduce(i, kind, features, slots)
        c.finish_token(i)
        c.saturate()
    return c


def test_conflict():
    assert unify(domains(case=['nom']), domains(case=['acc'])) is None
    assert unify(domains(case=['nom', 'acc']), domains(case=['acc'])) == domains(case=['acc'])


@pytest.mark.parametrize('parser', PARSERS)
def test_boundary_and_open_domain(parser):
    c = parser()
    c.begin_token(0)
    c.introduce(0, 'V')
    c.saturate()
    assert c.seal('V')[0] == 'UNRESOLVED'
    c.end_input()
    assert c.seal('V')[0] == 'UNRESOLVED'
    c.introduce(0, 'V', domains(tense=['past']))
    c.finish_token(0)
    assert c.seal('V')[0] == 'UNRESOLVED'
    c.saturate()
    assert c.seal('V')[0] == ('PROJECTIVE_AMBIGUOUS' if parser is SpanChart else 'FRAGMENT_AMBIGUOUS')
    with pytest.raises(ValueError):
        c.introduce(0, 'V')
    with pytest.raises(ValueError):
        c.begin_token(1)


@pytest.mark.parametrize('parser', PARSERS)
def test_unknown_token(parser):
    c = load(parser, [(('V', (), ()),), ()])
    c.end_input()
    assert c.seal('V')[0] == 'UNRESOLVED'


@pytest.mark.parametrize('parser', PARSERS)
def test_budget_and_required_slot(parser):
    c = load(parser, star(4), budget=5)
    c.end_input()
    assert c.exhausted and c.seal('V')[0] == 'UNRESOLVED'
    c = load(parser, [(('V', (), (Slot(0,'subject','NP'),)),)])
    c.end_input()
    assert c.seal('V')[0] == 'UNRESOLVED'
    c = load(parser, star(3))
    c.end_input()
    assert c.seal('V', extraction_budget=0)[0] == 'UNRESOLVED'


@pytest.mark.parametrize('parser', PARSERS)
def test_word_order(parser):
    for order in [('subject','verb','object'), ('object','subject','verb'), ('verb','object','subject')]:
        h = order.index('verb')
        data = [(('V', (), (Slot(h,'subject','NP',domains(case=['nom'])), Slot(h,'object','NP',domains(case=['acc'])))),) if role == 'verb' else (('NP',domains(case=['nom' if role == 'subject' else 'acc']),()),) for role in order]
        _, readings = run(parser,data)
        assert len(readings) == 1
        assert next(iter(readings)).links == {(h,'subject',order.index('subject')), (h,'object',order.index('object'))}


def test_real_ambiguity():
    _, a = run(Chart, ambiguous())
    _, b = run(SpanChart, ambiguous())
    assert a == b and len(b) == 2
    assert {next((h,r) for h,r,d in reading.links if d == 3) for reading in b} == {(1,'instrument'),(2,'attribute')}


def test_packed_distinct_interpretations():
    c = load(SpanChart, packed_ambiguity())
    c.end_input()
    roots = [i for i,item in enumerate(c.items) if item.start == 0 and item.stop == 3 and not item.slots and item.kind == 'V']
    assert len(roots) == 1 and len(c.edges[roots[0]]) == 2
    _, a = run(Chart,packed_ambiguity())
    status,b = c.seal('V')
    assert status == 'PROJECTIVE_AMBIGUOUS' and a == b and len(b) == 2


def projective(reading):
    children = {}
    for h,_,d in reading.links:
        children.setdefault(h,[]).append(d)
    def descendants(h):
        return {h}.union(*(descendants(d) for d in children.get(h,[])))
    for h in children:
        covered = descendants(h)
        if max(covered)-min(covered)+1 != len(covered):
            return False
    return True


def test_crossing_counterexample():
    _, a = run(Chart,crossing())
    _, b = run(SpanChart,crossing())
    assert len(a) == 1 and not b and not projective(next(iter(a)))


def test_projective_uniqueness_does_not_imply_global_uniqueness():
    _, a = run(Chart,mixed())
    status, b = run(SpanChart,mixed())
    assert len(a) == 2 and len(b) == 1 and status['status'] == 'PROJECTIVE_UNIQUE'
    assert b == frozenset(r for r in a if projective(r))


def test_seeded_differential():
    rng = random.Random(104)
    nonempty = 0
    for _ in range(100):
        n = rng.randint(2,5)
        head = rng.randrange(n)
        data = []
        for i in range(n):
            kind = 'V' if i == head else 'NP'
            slots = tuple(Slot(i,f'r{j}','NP',domains(case=[rng.choice(('nom','acc'))]),required=rng.choice((True,False))) for j in range(rng.randrange(3)))
            features = domains(case=[rng.choice(('nom','acc'))]) if i != head else ()
            data.append(((kind,features,slots),))
        sa,a = run(Chart,data)
        sb,b = run(SpanChart,data)
        assert sa['work'] < 100_000 and sb['work'] < 100_000
        nonempty += bool(b)
        assert b == frozenset(r for r in a if projective(r))
    assert nonempty >= 10


def test_star_exact_oracle():
    for n in (4,8,12,68):
        _, b = run(SpanChart,star(n))
        assert b == {Reading(tuple((i,()) for i in range(n+1)),frozenset((0,f'r{i}',i) for i in range(1,n+1)))}
