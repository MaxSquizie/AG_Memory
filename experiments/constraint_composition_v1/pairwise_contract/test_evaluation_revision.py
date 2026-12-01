from copy import deepcopy
import hashlib
from types import SimpleNamespace as NS
import pytest
from evaluation_contract import legacy_projection, legacy_projection_before, wilson
from corpus_audit import normalize, read_corpus, overlap
from annotation_workflow import prepare, compare_annotations


def projection_fixture(terminal='?'):
    words=['Иван','читает','книгу']
    links=[NS(role='subject',head=1),NS(role='predicate',head=None),NS(role='object',head=1)]
    result=NS(tokens=[NS(surface=w) for w in words+([terminal] if terminal else [])],analyses=[links])
    return words,links,result


@pytest.mark.parametrize('terminal',['','.','?','!'])
def test_exact_grammar_words(terminal):
    words,links,result=projection_fixture(terminal)
    expected={frozenset({(0,1,'nsubj'),(1,-1,'root'),(2,1,'obj')})}
    assert legacy_projection(result,words,terminal,list(enumerate(words)))==(frozenset(expected),'')
    if terminal:
        assert legacy_projection_before(result,words,terminal)[1]=='TREE_ALIGNMENT'
        links.append(NS(role='punctuation',head=1))
        assert legacy_projection(result,words,terminal,list(enumerate(words)))[1]=='TREE_ALIGNMENT'


def test_changed_parser_contract():
    words,_,result=projection_fixture()
    assert legacy_projection(result,words,'?',list(enumerate(words+['?'])))[1]=='GRAMMAR_WORDS_CONTRACT'
    assert legacy_projection(result,words,'?',[(1,'Иван'),(0,'читает'),(2,'книгу')])[1]=='GRAMMAR_WORDS_CONTRACT'
    result.tokens.pop()
    assert legacy_projection(result,words,'?',list(enumerate(words)))[1]=='TOKEN_ALIGNMENT'


def test_wilson_bounds():
    assert wilson(0,0) is None
    assert wilson(5,9)==pytest.approx([0.2666512935,0.8112214789])
    assert wilson(0,1)==pytest.approx([0,0.7934506856])
    with pytest.raises(ValueError):
        wilson(2,1)


def corpus(tmp_path,n=50):
    path=tmp_path/'dev.conllu'
    data=''.join(f'# sent_id = dev-s{i}\n# text = Текст {i}.\n1\tТекст\t_\t_\t_\t_\t0\troot\t_\t_\n\n' for i in range(1,n+1)).encode()
    path.write_bytes(data)
    blob=hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()
    return path,blob


def test_overlap_and_integrity(tmp_path):
    assert normalize('Ёлка,\u00a0Ａ!')==normalize('елка a')
    path,blob=corpus(tmp_path,2)
    source=read_corpus(path,blob)
    target={'other':{'text':'ТЕКСТ 1!'},'dev-s2':{'text':'другое'}}
    assert overlap(source,target)==dict(source_count=2,target_count=2,matching_source_records=1,matching_unique_texts=1,matching_ids=1)
    path.write_bytes(path.read_bytes()+b'\n')
    with pytest.raises(ValueError):
        read_corpus(path,blob)


def completed_annotations(tmp_path):
    path,blob=corpus(tmp_path)
    template,mapping=prepare(path,dict(ids=[f'dev-s{i}' for i in range(1,51)],corpus_git_blob=blob,batch_id='test'))
    assert mapping['a050']=='dev-s50' and len(template['records'])==50
    assert all(r['syntax']['label'] is None and r['semantics']['label'] is None for r in template['records'])
    a,b=deepcopy(template),deepcopy(template)
    a['annotator_id']='A';b['annotator_id']='B'
    for doc in (a,b):
        for i,row in enumerate(doc['records']):
            for level in ('syntax','semantics'):
                row[level]=dict(label='UNIQUE' if i<25 else 'AMBIGUOUS',alternatives=['reading1'] if i<25 else ['reading1','reading2'],notes='')
    return a,b


def test_annotation_agreement(tmp_path):
    a,b=completed_annotations(tmp_path)
    assert compare_annotations(a,b)['syntax']['cohen_kappa']==1
    b['records'][0]['syntax']=dict(label='AMBIGUOUS',alternatives=['reading1','reading2'],notes='')
    score=compare_annotations(a,b)['syntax']
    assert score['exact_label_agreement']==pytest.approx(.98)
    assert score['cohen_kappa']==pytest.approx(.96)
    assert score['disagreements']==['a001']


def test_incomplete_annotation_rejected(tmp_path):
    a,b=completed_annotations(tmp_path)
    b['records'][0]['syntax']['label']=None
    with pytest.raises(ValueError):
        compare_annotations(a,b)
