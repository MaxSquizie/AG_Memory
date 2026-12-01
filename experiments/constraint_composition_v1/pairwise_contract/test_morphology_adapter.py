from types import SimpleNamespace as NS
import json
from pathlib import Path
import pytest
from compare_morphology import morphology
from comparison_support import extend_diagnostic_manifest


class TypedPOS(str):
    def __eq__(self, other):
        if other not in ('NOUN','ADVB','CONJ','INFN','VERB','NPRO','ADJF'):
            raise ValueError(f'{other!r} is not a valid grammeme')
        return super().__eq__(other)

    __hash__ = str.__hash__


@pytest.mark.parametrize('word,raw,pos,person', [('и','CONJ','CONJ',''),('быстро','ADVB','ADVB',''),('читать','INFN','INFN',''),('Иван','NOUN','PROPN','3')])
def test_typed_pos_adapter(word,raw,pos,person):
    tag=NS(POS=TypedPOS(raw),grammemes={'Name'} if word=='Иван' else set(),person=None,case=None,number=None,gender=None,transitivity=None)
    analyzer=NS(parse=lambda _: [NS(tag=tag,normal_form=word.lower(),is_known=True)])
    reading,=morphology(analyzer,word)
    assert reading.pos==pos and type(reading.pos) is str
    assert reading.person==person


def test_real_pymorphy_adapter():
    pymorphy3=pytest.importorskip('pymorphy3')
    analyzer=pymorphy3.MorphAnalyzer(lang='ru')
    for word,pos in [('и','CONJ'),('быстро','ADVB'),('читать','INFN'),('Иван','PROPN')]:
        readings=morphology(analyzer,word)
        assert any(r.pos==pos for r in readings)
        assert all(type(r.pos) is str and type(r.transitivity) is str for r in readings)


def test_frozen_diagnostic_extension():
    root=Path(__file__).parent
    diagnostic=json.loads((root/'gsd_diagnostic_manifest.json').read_text(encoding='utf-8'))
    annotation=json.loads((root/'annotation_manifest.json').read_text(encoding='utf-8'))
    result=extend_diagnostic_manifest(diagnostic,annotation)
    assert len(result['classes']['diagnostic_39'])==39
    assert len(result['classes']['additional_11'])==11
    assert set(result['classes']['diagnostic_39']).isdisjoint(result['classes']['additional_11'])
    assert set().union(*map(set,result['classes'].values()))==set(annotation['ids'])
    assert 'diagnostic_39' not in diagnostic['classes']
    with pytest.raises(ValueError):
        extend_diagnostic_manifest(diagnostic,{**annotation,'extra_ids':annotation['extra_ids']+[annotation['ids'][0]]})
