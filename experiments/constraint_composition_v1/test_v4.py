from itertools import product
from random import Random
import pytest
from core import Slot, domains, unify
from checks import star, crossing, mixed
from stress import ambiguous, packed_ambiguity
from experiment_v3 import random_small, random_large, tree_oracle
from csp_v4 import CSP, Limit
from oracle_v4 import oracle, independent_unify


def compare(data):
    result = CSP().solve(data)
    expected = oracle(data)
    assert expected == tree_oracle(data)
    assert result.status == ('COMPLETE' if expected else 'NO_SOLUTION')
    assert (result.readings() if expected else frozenset()) == expected


def test_unify():
    options = [None, frozenset(), frozenset('a'), frozenset('b'), frozenset('ab')]
    ds = [tuple((k,v) for k,v in zip('xy',vs) if v is not None) for vs in product(options,repeat=2)]
    def combine(a,b):
        return None if a is None or b is None else unify(a,b)
    for a,b in product(ds,repeat=2):
        assert unify(a,b)==unify(b,a)==independent_unify(a,b)
        if a==b:
            assert unify(a,b)==(a if all(v for _,v in a) else None)
    for a,b,c in product(ds,repeat=3):
        assert combine(combine(a,b),c)==combine(a,combine(b,c))


@pytest.mark.parametrize('data',[crossing(),mixed(),ambiguous(),packed_ambiguity()])
def test_controls(data):
    compare(data)


@pytest.mark.parametrize('n',range(2,7))
def test_all_trees(n):
    data = [(('V' if i==0 else f'X{i}',(),tuple(Slot(i,f'r{j}',f'X{j}',required=False) for j in range(1,n) if i!=j)),) for i in range(n)]
    compare(data)
    assert CSP().solve(data).assignments == n**(n-2)


def test_star():
    for n in (4,8,12,68,256,1024):
        r=CSP().solve(star(n))
        assert r.status=='COMPLETE' and r.assignments==1
        assert r.metrics['domain_values']==n+1 and r.metrics['unify_calls']==n
        assert r.metrics['stored_values']==n+1 and r.metrics['search_states']==0
        assert len(next(iter(r.readings())).links)==n


def independent_pairs(n):
    return [(('V',(),tuple(Slot(0,f'{i}:{j}',f'X{i}') for i in range(n) for j in range(2))),)] + [((f'X{i}',(),()),) for i in range(n) for _ in range(2)]


def test_factorization():
    compare(independent_pairs(2))
    r=CSP().solve(independent_pairs(68))
    assert r.status=='COMPLETE' and r.assignments==2**68
    assert r.metrics['components']==68 and r.metrics['stored_rows']==136
    assert r.metrics['largest_component']==2
    with pytest.raises(Limit):
        r.readings()


def test_variants_and_roots():
    rng=Random(81)
    for _ in range(100):
        n=rng.randrange(2,6)
        data=[]
        for i in range(n):
            variants=[]
            for v in range(rng.randrange(1,3)):
                kind=rng.choice(('V','NP'))
                features=domains(case=[rng.choice(('nom','acc'))])
                slots=tuple(Slot(i,f'r{j}',rng.choice(('V','NP')),domains(case=[rng.choice(('nom','acc'))]),rng.choice((True,False))) for j in range(rng.randrange(3)))
                variants.append((kind,features,slots))
            data.append(tuple(variants))
        compare(data)


def test_random():
    rng=Random(104)
    for _ in range(100):
        compare(random_small(rng,rng.choice(range(2,7))))
    for _ in range(12):
        data = random_large(rng,rng.choice(range(10,13)))
        compare(data)
        r = CSP().solve(data)
        assert r.metrics['largest_component']==1
        assert r.metrics['stored_rows']==2*r.metrics['components']


def test_cycle_and_budget():
    data=[(('V',(),()),), (('A',(),(Slot(1,'b','B'),)),), (('B',(),(Slot(2,'a','A'),)),)]
    compare(data)
    assert CSP(budget=1).solve(star(68)).status=='UNRESOLVED'
    assert CSP(seconds=0).solve(star(68)).status=='UNRESOLVED'
    with pytest.raises(Limit):
        CSP(budget=1).solve(star(68)).readings()
