import pytest
from csp_v4 import CSP, Limit
from oracle_v4 import oracle
from correlations import matching, chain, chain_count, grid, matching_count, case_agreement, hall_conflict, cycle_choice, width


def exact(data, count):
    gold=oracle(data)
    assert len(gold)==count
    result=CSP().solve(data)
    assert result.status==('COMPLETE' if count else 'NO_SOLUTION')
    if count:
        assert result.assignments==count
        assert result.readings()==gold
    return result


def test_cardinality():
    r=exact(matching([(0,1)]*2,True),2)
    assert r.metrics['largest_component']==2
    for reading in r.readings():
        assert {rel for _,rel,_ in reading.links}=={'s0','s1'}


def test_agreement():
    r=exact(case_agreement(),2)
    assert r.metrics['largest_component']==3
    for reading in r.readings():
        subject=next(c for _,rel,c in reading.links if rel=='subject')
        features=dict(reading.facts)
        assert dict(features[0])['number']==dict(features[subject])['number']
        assert dict(features[subject])['case']=={'nom'}


def test_hall_conflict():
    c=CSP()
    d,factors=c.compile(hall_conflict(),'V')
    assert c.propagate(d,factors)
    assert all(len(d[i])==2 for i in (1,2,3))
    exact(hall_conflict(),0)


def test_cycle():
    r=exact(cycle_choice(),3)
    assert r.metrics['largest_component']==2
    assert all(not {(1,'b',2),(2,'a',1)}<=reading.links for reading in r.readings())


@pytest.mark.parametrize('n',range(2,7))
def test_chain(n):
    choices=chain(n)
    assert chain_count(n)==matching_count(choices)
    r=exact(matching(choices),chain_count(n))
    assert width(matching(choices))==1 and r.metrics['largest_component']==n


@pytest.mark.parametrize('shape',[(2,2),(2,4),(2,6),(4,4)])
def test_grid(shape):
    choices=grid(*shape)
    r=exact(matching(choices,True),matching_count(choices))
    assert r.metrics['largest_component']>1


def test_correlated_budget():
    r=CSP(budget=100).solve(matching(chain(12)))
    assert r.status=='UNRESOLVED' and r.assignments is None and not r.components
    with pytest.raises(Limit):
        r.readings()
