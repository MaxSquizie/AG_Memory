from itertools import islice
from random import Random
import pytest
from csp_v4 import CSP, Limit
from separators import SeparatorSolver
from oracle_v4 import oracle
from core import Slot
from checks import star, crossing, mixed
from stress import ambiguous, packed_ambiguity
from experiment_v3 import random_small, random_large
from test_v4 import independent_pairs
from correlations import matching, chain, chain_count, grid, matching_count, case_agreement, hall_conflict, cycle_choice


def check(data):
    r = SeparatorSolver().solve(data)
    gold = oracle(data)
    assert r.exists == bool(gold)
    old = CSP().solve(data)
    assert r.count == (old.assignments if gold else 0)
    assert r.readings() == gold
    supported, _ = r.supports()
    rows = list(r.enumerate())
    assert len(rows) == r.count == len({tuple(sorted(x.items())) for x in rows})
    if gold:
        assert supported == {i: frozenset(row[i] for row in rows) for i in rows[0]}
    else:
        assert supported == {}
    return r


@pytest.mark.parametrize('data',[crossing(),mixed(),ambiguous(),packed_ambiguity(),case_agreement(),hall_conflict(),cycle_choice(),independent_pairs(2)])
def test_controls(data):
    check(data)


@pytest.mark.parametrize('n',range(2,7))
def test_all_trees(n):
    data = [(('V' if i==0 else f'X{i}',(),tuple(Slot(i,f'r{j}',f'X{j}',required=False) for j in range(1,n) if i!=j)),) for i in range(n)]
    assert check(data).count == n**(n-2)


def test_random():
    rng=Random(104)
    for _ in range(100):
        check(random_small(rng,rng.choice(range(2,7))))
    for _ in range(12):
        check(random_large(rng,rng.choice(range(10,13))))


@pytest.mark.parametrize('n',[4,8,16,68,256,1024])
def test_chain(n):
    r=SeparatorSolver().solve(matching(chain(n)))
    assert r.exists and r.count==chain_count(n) and r.metrics['width']==1
    assert r.metrics['table_rows_examined']==9*n-6
    assert r.metrics['table_rows_stored'] <= 9*n
    assert r.metrics['separator_entries'] <= 3*n
    s,work=r.supports()
    assert len(s)==n+1 and all(len(s[i])==3 for i in range(1,n+1))
    assert work<=18*n
    rows=list(islice(r.enumerate(),3))
    assert len(rows)==3 and len({tuple(sorted(row.items())) for row in rows})==3
    for row in rows:
        slots=[v.slot for v in row.values() if v.slot is not None]
        assert len(slots)==n and len(set(slots))==n


@pytest.mark.parametrize('shape',[(2,4),(2,8),(2,12),(4,4),(4,6),(4,8),(6,6)])
def test_grids(shape):
    c=grid(*shape)
    r=SeparatorSolver().solve(matching(c,True))
    assert r.count==matching_count(c)
    assert r.metrics['table_rows_examined']<=r.metrics['buckets']*r.metrics['max_domain']**(r.metrics['width']+1)
    assert r.metrics['separator_entries']<=r.metrics['buckets']*r.metrics['max_domain']**r.metrics['width']
    if shape in [(2,4),(4,4)]:
        check(matching(c,True))


def test_hall_and_budget():
    c=CSP()
    d,f=c.compile(hall_conflict(),'V')
    assert c.propagate(d,f) and [len(d[i]) for i in (1,2,3)]==[2,2,2]
    r=SeparatorSolver().solve(hall_conflict())
    assert r.exists is False and r.count==0
    r=SeparatorSolver(budget=100).solve(matching(chain(68)))
    assert r.status=='UNRESOLVED' and r.count is None and r.exists is None
    with pytest.raises(Limit): r.supports()
    with pytest.raises(Limit): next(r.enumerate())
    r=SeparatorSolver().solve(matching(chain(68)))
    with pytest.raises(Limit): r.supports(budget=0)
    with pytest.raises(Limit): next(r.enumerate(budget=0))


def test_independence():
    r=SeparatorSolver().solve(independent_pairs(68))
    assert r.count==2**68 and r.metrics['width']==1
    assert r.metrics['table_rows_stored']<=68*6
    assert len(list(islice(r.enumerate(),3)))==3
    r=SeparatorSolver().solve(star(1024))
    assert r.count==1 and not r.buckets and len(r.supports()[0])==1025


def test_global_support():
    data=matching([(0,1),(0,1),(0,1,2)])
    c=CSP()
    d,f=c.compile(data,'V')
    assert c.propagate(d,f) and len(d[3])==3
    r=check(data)
    assert r.count==2
    assert {v.relation for v in r.supports()[0][3]}=={'s2'}


def test_assignment_projection_distinction():
    data=[(('V',(),()),('V',(),(Slot(0,'unused','NP',required=False),)))]
    r=check(data)
    assert r.count==2 and len(r.readings())==1


def test_lexical_variants_and_roots():
    from core import domains
    rng=Random(81)
    for _ in range(100):
        data=[]
        for i in range(rng.randrange(2,6)):
            variants=[]
            for v in range(rng.randrange(1,3)):
                kind=rng.choice(('V','NP'))
                features=domains(case=[rng.choice(('nom','acc'))])
                slots=tuple(Slot(i,f'r{j}',rng.choice(('V','NP')),domains(case=[rng.choice(('nom','acc'))]),rng.choice((True,False))) for j in range(rng.randrange(3)))
                variants.append((kind,features,slots))
            data.append(tuple(variants))
        check(data)
