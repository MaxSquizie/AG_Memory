import hashlib
from itertools import permutations
from random import Random
from types import SimpleNamespace as NS
import pytest
from comparison_support import legacy_projection, agreement, summarize, independent_assignments, EvaluationLimit, corpus_cases
from pair_smoke import Morph, PrefixPairs, batch_arcs, complete_assignments
import compare_morphology as compare_module


def result(words, links):
    return NS(tokens=[NS(surface=w) for w in words], analyses=[tuple(NS(role=r,head=h) for r,h in links)],status='PARSED_FRAGMENT',reason='',probes=[])


@pytest.mark.parametrize('words,links,terminal', [
    (['Иван','читает','новую','книгу'], [('subject',1),('predicate',None),('attribute',3),('object',1)], '?'),
    (['Книгу','новую','Иван','читает'], [('object',3),('attribute',0),('subject',3),('predicate',None)], '.'),
])
@pytest.mark.parametrize('terminal_in_tree',[False,True])
def test_terminal_alignment(words,links,terminal,terminal_in_tree):
    full=links+[('punctuation',next(i for i,(_,h) in enumerate(links) if h is None))] if terminal_in_tree else links
    legacy,reason=legacy_projection(result(words+[terminal],full),words,terminal)
    mapping={'subject':'nsubj','predicate':'root','attribute':'amod','object':'obj'}
    expected=frozenset((i,-1 if h is None else h,mapping[r]) for i,(r,h) in enumerate(links))
    assert reason=='' and legacy=={expected}


def test_alignment_not_silently_truncated():
    words=['Иван','читает']
    assert legacy_projection(result(words+['?'],[('subject',1)]),words,'?')[1]=='TREE_ALIGNMENT'
    assert legacy_projection(result(words+['?'],[('subject',2),('predicate',None),('punctuation',1)]),words,'?')[1]=='UNSUPPORTED_LEGACY_PROJECTION'
    assert legacy_projection(result(words+['?'],[('subject',1),('predicate',None),('object',1)]),words,'?')[1]=='UNSUPPORTED_TERMINAL_LINK'
    assert legacy_projection(result(words+['?'],[('subject',1),('predicate',None)]),list(reversed(words)),'?')[1]=='TOKEN_ALIGNMENT'
    assert legacy_projection(result(words,[('subject',1),('object',0)]),words,'')[1]=='INVALID_ROOT_COUNT'


def test_separate_outcomes():
    a,b=frozenset({1}),frozenset({2})
    pairs=[(a,a),(frozenset(),frozenset()),(a,b),(frozenset(),a),(a,frozenset()),(None,a),(a,None)]
    outcomes=[agreement(*p) for p in pairs]
    assert outcomes==['MATCH_NONEMPTY','BOTH_EMPTY','DIFFERENT_NONEMPTY','NEW_EMPTY','LEGACY_EMPTY','INCOMPARABLE','INCOMPARABLE']
    summary=summarize([{'outcome':x} for x in outcomes])
    assert summary['agreement_nonempty']==1/4 and summary['agreement_nonempty_over_all']==1/7
    assert summary['both_empty']==1 and summary['incomparable']==2
    assert summarize([{'outcome':'BOTH_EMPTY'}])['agreement_nonempty'] is None


FRAMES={'читать':(('obj','Acc'),)}
N=(Morph('мать','NOUN','Nom','Sing','Fem','3'),Morph('мать','NOUN','Acc','Sing','Fem','3'))
V=(Morph('читать','VERB',number='Sing',person='3'),)
A=(Morph('новый','ADJ','Acc','Sing','Fem'),)


def check(domains):
    p=PrefixPairs(FRAMES)
    for i,d in enumerate(domains,1):
        p.append(d)
        batch=batch_arcs(domains[:i],FRAMES)
        expected=independent_assignments(domains[:i],batch,('nsubj','obj'))
        assert p.arcs==batch
        assert complete_assignments(p.domains,p.arcs,('nsubj','obj'))==expected
    return p


@pytest.mark.parametrize('order',list(permutations((N,V,A,N))))
def test_independent_prefix_oracle(order):
    check(order)


def test_random_and_revision():
    rng=Random(81)
    variants=(*N,*V,*A,Morph('мать','NOUN','Gen','Sing','Fem','3'),Morph('читать','VERB',number='Plur',person='3'))
    for _ in range(100):
        domains=[tuple(rng.sample(variants,rng.randint(1,2))) for _ in range(rng.randint(1,5))]
        p=check(domains)
        p.replace_readings(0,N)
        assert complete_assignments(p.domains,p.arcs,('nsubj','obj'))==independent_assignments(p.domains,batch_arcs(p.domains,FRAMES),('nsubj','obj'))


def test_oracle_budget():
    p=check([N,V,N])
    with pytest.raises(EvaluationLimit):
        independent_assignments(p.domains,p.arcs,('nsubj','obj'),1)


def test_manifest(tmp_path):
    file=tmp_path/'sample.conllu'
    data=b'# sent_id = a\n# text = test\n\n# sent_id = b\n# text = another\n'
    file.write_bytes(data)
    manifest={'corpus_git_blob':hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest(),'classes':{'question':['a'],'simple':['a','b'],'ambiguity':[]}}
    assert corpus_cases(file,manifest)==[('a','test',['question','simple']),('b','another',['simple'])]
    file.write_bytes(data+b'\n')
    with pytest.raises(ValueError):
        corpus_cases(file,manifest)


def test_compare_pipeline(monkeypatch):
    mapping={'Мать':N,'мать':N,'читает':V}
    monkeypatch.setattr(compare_module,'morphology',lambda _,word:mapping[word])
    def analyze(text):
        base=result(['Мать','читает','мать','?'],[('subject',1),('predicate',None),('object',1)])
        base.analyses.append(tuple(NS(role=r,head=h) for r,h in [('object',1),('predicate',None),('subject',1)]))
        return base
    report=compare_module.compare(None,FRAMES,analyze,'Мать читает мать?')
    assert report['outcome']=='MATCH_NONEMPTY'
    assert all(s['arc_equal'] and s['assignment_equal'] and s['oracle_equal'] for s in report['stages'])
    assert compare_module.compare(None,FRAMES,analyze,'Мать читает мать?',limit=1)['outcome']=='INCOMPARABLE'
