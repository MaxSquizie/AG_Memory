import os
from pathlib import Path
import subprocess
import sys
import pytest


@pytest.mark.parametrize('suffix',['','.','?','!','?  '])
def test_actual_legacy_words(suffix):
    value=os.environ.get('AG_LEGACY_ROOT')
    if not value:
        pytest.skip('set AG_LEGACY_ROOT to frozen legacy checkout')
    root=Path(value).resolve()
    sha=subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],text=True).strip()
    assert sha=='e8a8f2c28b7366cf0af011ded5ba749f89bcc548'
    program="""
import sys
sys.path.insert(0,sys.argv[1])
from ah.russian_grammar import analyze
from evaluation_contract import legacy_projection
text=sys.argv[2]
words=['Иван','читает','новую','книгу']
terminal=text.rstrip()[-1] if text.rstrip()[-1] in '.?!' else ''
fed=[]
r=analyze(text,on_nominal_step=lambda s:fed.append((s.index,s.surface)))
assert r.source==text
assert fed==list(enumerate(words))
assert [t.surface for t in r.tokens]==words+([terminal] if terminal else [])
assert r.analyses and all(len(tree)==len(words) for tree in r.analyses)
trees,reason=legacy_projection(r,words,terminal,fed)
assert trees and not reason
"""
    subprocess.run([sys.executable,'-c',program,str(root/'src'),'Иван читает новую книгу'+suffix],cwd=Path(__file__).parent,check=True,timeout=30)
