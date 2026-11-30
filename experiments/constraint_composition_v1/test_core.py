from core import Chart, Slot, domains, unify


def chart(budget=100_000):
    c = Chart(budget)
    c.introduce(0, 'NP', domains(case=['nom']))
    c.introduce(1, 'V', slots=(Slot(1, 'subject', 'NP', domains(case=['nom'])),
                               Slot(1, 'object', 'NP', domains(case=['acc'])),
                               Slot(1, 'instrument', 'PP', required=False)))
    c.saturate()
    c.introduce(2, 'NP', domains(case=['acc']), (Slot(2, 'attribute', 'PP', required=False),))
    c.saturate()
    c.introduce(3, 'PP', slots=(Slot(3, 'complement', 'NP', domains(case=['ins'])),))
    c.introduce(4, 'NP', domains(case=['ins']))
    c.saturate()
    return c


def test_conflict():
    assert unify(domains(case=['nom']), domains(case=['acc'])) is None
    assert unify(domains(case=['nom', 'acc']), domains(case=['acc'])) == domains(case=['acc'])


def test_ambiguity_and_packing():
    c = chart()
    status, roots = c.seal('V', boundary_verified=True, model_complete=True)
    assert status == 'AMBIGUOUS'
    assert len(roots) == 2
    assert {next((a, r) for a, r, b in c.items[i].links if b == 3) for i in roots} == {(1, 'instrument'), (2, 'attribute')}
    assert all(len(c.edges[i]) > 1 for i in roots)
    for i, edges in c.edges.items():
        for edge in edges:
            if edge[0] == 'compose':
                assert all(len(c.items[j].coverage) < len(c.items[i].coverage) for j in edge[1:3])


def test_unfinished_search_never_resolves():
    c = chart()
    assert c.seal('V') == ('UNRESOLVED', ())
    assert c.seal('V', boundary_verified=True) == ('UNRESOLVED', ())
    c = chart(8)
    assert c.exhausted
    assert c.seal('V', boundary_verified=True, model_complete=True) == ('UNRESOLVED', ())


def test_word_order():
    for order in [('subject', 'verb', 'object'), ('object', 'subject', 'verb'), ('verb', 'object', 'subject')]:
        c = Chart()
        for i, role in enumerate(order):
            if role == 'verb':
                c.introduce(i, 'V', slots=(Slot(i, 'subject', 'NP', domains(case=['nom'])), Slot(i, 'object', 'NP', domains(case=['acc']))))
            else:
                c.introduce(i, 'NP', domains(case=['nom' if role == 'subject' else 'acc']))
            c.saturate()
            assert c.seal('V', model_complete=True) == ('UNRESOLVED', ())
        status, roots = c.seal('V', boundary_verified=True, model_complete=True)
        assert status == 'RESOLVED'
        h = order.index('verb')
        assert c.items[roots[0]].links == {(h, 'subject', order.index('subject')), (h, 'object', order.index('object'))}


def test_required_slot():
    c = Chart()
    c.introduce(0, 'V', slots=(Slot(0, 'subject', 'NP'),))
    c.saturate()
    assert c.seal('V', boundary_verified=True, model_complete=True) == ('UNRESOLVED', ())
