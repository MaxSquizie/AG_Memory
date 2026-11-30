import pytest
from dataclasses import replace
from pathlib import Path
from itertools import combinations
import pair_smoke
from pair_smoke import Morph, PrefixPairs, complete_fixture, complete_assignments, batch_arcs, load_frames, structural_projection


IVAN = Morph('иван', 'PROPN', 'Nom', 'Sing', 'Masc', '3')
READ = Morph('читать', 'VERB', number='Sing', person='3')
BOOK = Morph('книга', 'NOUN', 'Acc', 'Sing', 'Fem', '3')
NEW = Morph('новый', 'ADJ', 'Acc', 'Sing', 'Fem')
MOTHER = tuple(Morph('мать', 'NOUN', c, 'Sing', 'Fem', '3') for c in ('Nom', 'Acc'))
DAUGHTER = tuple(Morph('дочь', 'NOUN', c, 'Sing', 'Fem', '3') for c in ('Nom', 'Acc'))
LOVE = Morph('любить', 'VERB', number='Sing', person='3')
MARIA = tuple(Morph('мария', 'PROPN', c, 'Sing', 'Fem', '3') for c in ('Gen', 'Dat'))
PASS = Morph('передать', 'VERB', number='Sing', gender='Masc')
FRAMES = load_frames(Path(__file__).with_name('frames.tsv'))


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


@pytest.mark.xfail(strict=True, reason='GENITIVE_OVERGENERATION: unrestricted genitive modification of a PROPN head')
def test_genitive_dative_no_extra_attachment():
    p = build([(BOOK,), MARIA, (PASS,), (IVAN,)])
    common = {('передать','obj','книга'),('передать','nsubj','иван')}
    assert complete_fixture(p, ('nsubj','obj')) == {frozenset(common | {('книга','nmod','мария')}), frozenset(common | {('передать','iobj','мария')})}


def test_incompatible_agreement():
    p = build([(IVAN,), (Morph('читать','VERB',number='Plur',person='3'),), (BOOK,)])
    assert not complete_fixture(p, ('nsubj','obj'))
    assert all(a.label != 'nsubj' for a in p.arcs)


@pytest.mark.parametrize('domains', [
    [(IVAN,), (READ,), (NEW,), (BOOK,)],
    [(NEW,), (BOOK,), (READ,), (IVAN,)],
    [MOTHER, (LOVE,), DAUGHTER],
    [MOTHER, (LOVE,), MOTHER],
    [(BOOK,), MARIA, (PASS,), (IVAN,)],
    [(IVAN,), (replace(READ, number='Plur'),), (BOOK,)],
])
def test_prefix_batch_equivalence(domains):
    p = PrefixPairs(FRAMES)
    for end, readings in enumerate(domains, 1):
        p.append(readings)
        batch = batch_arcs(domains[:end], FRAMES)
        assert p.arcs == batch
        assert complete_assignments(p.domains, p.arcs, ('nsubj','obj')) == complete_assignments(domains[:end], batch, ('nsubj','obj'))
    assert len(p.checked) == len(set(p.checked)) == len(domains)*(len(domains)-1)//2


def test_lexeme_substitution(tmp_path):
    original = build([(IVAN,), (READ,), (NEW,), (BOOK,)])
    path = tmp_path / 'frames.tsv'
    path.write_text('замена\tobj\tAcc\n', encoding='utf-8')
    replaced = PrefixPairs(load_frames(path))
    for domain in [(IVAN,), (replace(READ, lemma='замена'),), (NEW,), (BOOK,)]:
        replaced.append(domain)
    assert original.arcs == replaced.arcs
    assert complete_assignments(original.domains, original.arcs, ('nsubj','obj')) == complete_assignments(replaced.domains, replaced.arcs, ('nsubj','obj'))
    assert FRAMES['читать'] == FRAMES['любить']


def test_measured_pair_calls(monkeypatch):
    calls = []
    checks = []
    real_pair = pair_smoke.evaluate_pair
    real_relation = pair_smoke.relations
    def pair(domains, a, b, frames):
        calls.append((a,b))
        return real_pair(domains,a,b,frames)
    def relation(h,d,frames):
        checks.append((h,d))
        return real_relation(h,d,frames)
    monkeypatch.setattr(pair_smoke,'evaluate_pair',pair)
    monkeypatch.setattr(pair_smoke,'relations',relation)
    domains = [MOTHER,(LOVE,),DAUGHTER]
    p = build(domains)
    assert calls == [(0,1),(0,2),(1,2)]
    assert len(checks) == p.reading_checks == 2*sum(len(a)*len(b) for a,b in combinations(domains,2)) == 16
    assert len(calls) == len(set(calls)) == 3


def test_revision_incident_pairs_only():
    p = build([(IVAN,), (READ,), (NEW,), (BOOK,)])
    original = p.arcs.copy()
    old_count = len(p.checked)
    p.replace_readings(1, (replace(READ, number='Plur'),))
    assert p.checked[old_count:] == [(0,1),(1,2),(1,3)]
    assert p.arcs == batch_arcs(p.domains, FRAMES)
    assert not complete_assignments(p.domains,p.arcs,('nsubj','obj'))
    assert {a for a in original if 1 not in (a.head,a.dependent)} == {a for a in p.arcs if 1 not in (a.head,a.dependent)}
    p.replace_readings(1,(READ,))
    assert p.arcs == original
    assert len(set(p.check_versions)) == len(p.check_versions)
    count=len(p.checked)
    p.replace_readings(1,(READ,))
    assert len(p.checked)==count


def test_repeated_addresses():
    p=build([MOTHER,(LOVE,),MOTHER])
    trees=structural_projection(complete_assignments(p.domains,p.arcs,('nsubj','obj')))
    assert trees == {frozenset({(1,-1,'root'),(0,1,'nsubj'),(2,1,'obj')}),frozenset({(1,-1,'root'),(2,1,'nsubj'),(0,1,'obj')})}
