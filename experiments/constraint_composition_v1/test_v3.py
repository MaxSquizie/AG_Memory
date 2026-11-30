from math import pow
from random import Random
import pytest
from experiment_v3 import IntervalChart, intervals, random_small, random_large, run, tree_oracle, widths
from checks import star, crossing, mixed
from core import Slot, domains
from rejection import Level, Reason, reject


@pytest.mark.parametrize('n', range(2,7))
def test_all_rooted_trees(n):
    data = [(('V' if i == 0 else f'X{i}', (), tuple(Slot(i,f'r{j}',f'X{j}',required=False) for j in range(1,n) if j != i)),) for i in range(n)]
    gold = tree_oracle(data)
    assert len(gold) == n ** (n-2)
    w = {r: widths(r) for r in gold}
    for k in (1,2,3,None):
        m, got = run(data,k,500_000)
        assert got == frozenset(r for r in gold if k is None or w[r][1] <= k)
        assert m['max_intervals'] <= (k or n)


def test_controls():
    assert run(crossing(),1)[1] == frozenset()
    assert run(crossing(),2)[1] == tree_oracle(crossing())
    m,r = run(mixed(),1)
    assert m['status'] == 'BOUNDED_UNIQUE' and len(r) == 1
    assert run(mixed(),2)[1] == tree_oracle(mixed())
    m,r = run(star(68),1)
    assert len(r) == 1 and len(next(iter(r)).links) == 68 and m['status'] == 'BOUNDED_UNIQUE'
    for k in (2,3,None):
        m,r = run(star(68),k)
        assert m['status'] == 'UNRESOLVED' and m['work'] == 100_000 and not r


def test_lexical_variants():
    data = [(('V',(),(Slot(0,'object','NP',domains(case=['acc'])),)),), (('NP',domains(case=['acc','nom']),()),('NP',domains(case=['nom']),()))]
    assert run(data,1)[1] == tree_oracle(data)
    assert len(tree_oracle(data)) == 1


def test_conditional_closure():
    c = IntervalChart(2)
    c.begin_token(0)
    c.introduce(0,'V')
    c.saturate()
    assert c.seal('V')[0] == 'UNRESOLVED'
    c.end_input()
    assert c.seal('V')[0] == 'UNRESOLVED'
    c.finish_token(0)
    assert c.seal('V')[0] == 'FRAGMENT_UNIQUE'
    assert c.seal('V',extraction_budget=0)[0] == 'UNRESOLVED'
    with pytest.raises(ValueError):
        c.introduce(0,'V')


def test_reason_matrix():
    for level in Level:
        for reason in Reason:
            if reason.value == level:
                r = reject(level,reason,'h','proof','v1')
                assert r.action == ('DENY_ADMISSION' if level == Level.L4 else 'REJECT_HYPOTHESIS')
            else:
                with pytest.raises(ValueError):
                    reject(level,reason,'h','proof','v1')
    for reason in ('UNKNOWN_WORD','LOW_PROBABILITY','RARE_WORD_ORDER','NO_REFERENT','INTERVAL_CAP'):
        for level in Level:
            with pytest.raises(ValueError):
                reject(level,reason,'h','proof','v1')
    with pytest.raises(ValueError):
        reject(Level.L1,Reason.SYNTACTIC_CONFLICT,'h','','v1')


def test_random_oracle():
    rng = Random(104)
    for sizes,count in [(range(2,7),100),(range(10,13),12)]:
        ambiguous = completed = 0
        for _ in range(count):
            n = rng.choice(sizes)
            data = (random_small if count==100 else random_large)(rng,n)
            gold = tree_oracle(data)
            ambiguous += len(gold)>1
            w = {r:widths(r) for r in gold}
            for k in (1,2,3,None):
                m,r = run(data,k,200_000)
                if m['status']=='UNRESOLVED' and m['work']==200_000:
                    assert not r
                    continue
                completed += 1
                assert r == frozenset(x for x in gold if k is None or w[x][1]<=k)
                if m['status'].startswith('FRAGMENT'):
                    assert r == gold
        assert ambiguous >= (4 if count==100 else 12)
        assert completed >= (400 if count==100 else 30)
