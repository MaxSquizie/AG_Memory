import pytest
from pair_smoke import Morph, PrefixPairs, complete_fixture


IVAN = Morph('иван', 'PROPN', 'Nom', 'Sing', 'Masc', '3')
READ = Morph('читать', 'VERB', number='Sing', person='3')
BOOK = Morph('книга', 'NOUN', 'Acc', 'Sing', 'Fem', '3')
NEW = Morph('новый', 'ADJ', 'Acc', 'Sing', 'Fem')
MOTHER = tuple(Morph('мать', 'NOUN', c, 'Sing', 'Fem', '3') for c in ('Nom', 'Acc'))
DAUGHTER = tuple(Morph('дочь', 'NOUN', c, 'Sing', 'Fem', '3') for c in ('Nom', 'Acc'))
LOVE = Morph('любить', 'VERB', number='Sing', person='3')
MARIA = tuple(Morph('мария', 'PROPN', c, 'Sing', 'Fem', '3') for c in ('Gen', 'Dat'))
PASS = Morph('передать', 'VERB', number='Sing', gender='Masc')
FRAMES = {'читать': (('obj', 'Acc'),), 'любить': (('obj', 'Acc'),), 'передать': (('obj', 'Acc'), ('iobj', 'Dat'))}


def build(domains):
    p = PrefixPairs(FRAMES)
    for readings in domains:
        previous = set(p.arcs)
        p.append(readings)
        assert previous <= p.arcs
    return p


@pytest.mark.parametrize('order', [(IVAN, READ, NEW, BOOK), (NEW, BOOK, READ, IVAN), (IVAN, READ, BOOK, NEW), (BOOK, NEW, IVAN, READ)])
def test_source_order(order):
    p = build([(v,) for v in order])
    assert len(p.checked) == 6 and len(set(p.checked)) == 6
    assert complete_fixture(p, ('nsubj', 'obj')) == {frozenset({('читать','nsubj','иван'), ('читать','obj','книга'), ('книга','amod','новый')})}


def test_roles_derived_from_pair():
    p = build([MOTHER])
    assert not p.arcs
    p.append((LOVE,))
    assert {a.label for a in p.arcs} == {'nsubj', 'obj'}
    p.append(DAUGHTER)
    assert complete_fixture(p, ('nsubj','obj')) == {frozenset({('любить','nsubj','мать'),('любить','obj','дочь')}), frozenset({('любить','nsubj','дочь'),('любить','obj','мать')})}


def test_genitive_dative():
    p = build([(BOOK,), MARIA])
    assert {(a.label, a.dependent_reading) for a in p.arcs} == {('nmod',0)}
    p.append((PASS,))
    p.append((IVAN,))
    common = {('передать','obj','книга'),('передать','nsubj','иван')}
    readings = complete_fixture(p, ('nsubj','obj'))
    assert {frozenset(common | {('книга','nmod','мария')}), frozenset(common | {('передать','iobj','мария')})} <= readings
    assert readings - {frozenset(common | {('книга','nmod','мария')}), frozenset(common | {('передать','iobj','мария')})} == {frozenset(common | {('иван','nmod','мария')})}


def test_incompatible_agreement():
    p = build([(IVAN,), (Morph('читать','VERB',number='Plur',person='3'),), (BOOK,)])
    assert not complete_fixture(p, ('nsubj','obj'))
    assert all(a.label != 'nsubj' for a in p.arcs)
