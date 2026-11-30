import argparse
import hashlib
import importlib.metadata
import json
from dataclasses import asdict
from pathlib import Path
import platform
import re
import subprocess
import sys

from pair_smoke import Morph, PrefixPairs, batch_arcs, complete_assignments, structural_projection


BASE = 'e8a8f2c28b7366cf0af011ded5ba749f89bcc548'
CASES = {'nomn':'Nom','gent':'Gen','gen1':'Gen','gen2':'Gen','datv':'Dat','accs':'Acc','acc2':'Acc','ablt':'Ins','loct':'Loc','loc1':'Loc','loc2':'Loc','voct':'Voc'}
POS = {'NOUN':'NOUN','NPRO':'PRON','VERB':'VERB','ADJF':'ADJ'}
NUMBERS = {'sing':'Sing','plur':'Plur'}
GENDERS = {'masc':'Masc','femn':'Fem','neut':'Neut'}
PERSONS = {'1per':'1','2per':'2','3per':'3'}
ROLES = {'subject':'nsubj','object':'obj','attribute':'amod','recipient':'iobj','oblique':'obl','predicate':'root'}


def load_legacy_frames(directory):
    roles = {}
    for line in (directory/'bare_roles.tsv').read_text(encoding='utf-8').splitlines():
        lemma, case, role = line.split('\t')
        roles[lemma,case] = role
    frames = {}
    for line in (directory/'bare_government.tsv').read_text(encoding='utf-8').splitlines():
        lemma, cases = line.split('\t')
        for case in cases.split():
            if case not in CASES:
                raise ValueError(f'Unsupported case in frame data: {case}')
            role = roles.get((lemma,case),'oblique')
            frames.setdefault(lemma,set()).add((ROLES.get(role,'obl'),CASES[case]))
    return {lemma:tuple(sorted(values)) for lemma,values in frames.items()}


def morphology(analyzer, surface):
    out = []
    for parse in analyzer.parse(surface):
        tag = parse.tag
        pos = POS.get(tag.POS, tag.POS or 'OTHER')
        if pos == 'NOUN' and any(x in tag.grammemes for x in ('Name','Surn','Patr')):
            pos = 'PROPN'
        person = PERSONS.get(tag.person,'3' if pos in ('NOUN','PROPN') else '')
        reading = Morph(parse.normal_form,pos,CASES.get(tag.case,''),NUMBERS.get(tag.number,''),
                        GENDERS.get(tag.gender,''),person,tag.transitivity or '',str(tag),
                        'dictionary' if parse.is_known else 'predicted')
        out.append(reading)
    return tuple(dict.fromkeys(out))


def tokens(text):
    surfaces = re.findall(r'\w+|[^\w\s]',text,flags=re.UNICODE)
    if surfaces and surfaces[-1] in ('.','?','!'):
        return surfaces[:-1], surfaces[-1]
    return surfaces, ''


def legacy_projection(result, words, terminal):
    surfaces = [t.surface for t in result.tokens]
    if surfaces != words+([terminal] if terminal else []):
        return None, 'TOKEN_ALIGNMENT'
    trees = set()
    for tree in result.analyses:
        if len(tree) != len(surfaces):
            return None, 'TREE_ALIGNMENT'
        rows = set()
        for i,link in enumerate(tree[:len(words)]):
            label = 'root' if link.head is None and link.role == 'predicate' else ROLES.get(link.role)
            if not label or (link.head is None) != (label == 'root') or (link.head is not None and not 0 <= link.head < len(words)):
                return None, 'UNSUPPORTED_LEGACY_PROJECTION'
            rows.add((i,-1 if link.head is None else link.head,label))
        trees.add(frozenset(rows))
    return frozenset(trees), ''


def serialized(trees):
    return None if trees is None else sorted(sorted(tree) for tree in trees)


def compare(analyzer, frames, analyze, text):
    words, terminal = tokens(text)
    domains = [morphology(analyzer,word) for word in words]
    p = PrefixPairs(frames)
    stages = []
    for i,domain in enumerate(domains,1):
        p.append(domain)
        batch = batch_arcs(domains[:i],frames)
        inc = complete_assignments(p.domains,p.arcs,('nsubj','obj'))
        ref = complete_assignments(domains[:i],batch,('nsubj','obj'))
        stages.append(dict(prefix=i,arc_equal=p.arcs==batch,assignment_equal=inc==ref,assignments=len(inc),pairs=len(p.checked),reading_checks=p.reading_checks))
    candidate = structural_projection(complete_assignments(p.domains,p.arcs,('nsubj','obj')))
    legacy = analyze(text)
    gold, reason = legacy_projection(legacy,words,terminal)
    return dict(text=text,words=words,terminal_ignored_for_syntax=terminal,domains=[[asdict(r) for r in d] for d in domains],
                stages=stages,candidate=serialized(candidate),legacy=serialized(gold),legacy_status=legacy.status,
                legacy_reason=legacy.reason,legacy_probes=len(legacy.probes),projection_reason=reason,
                equal=None if gold is None else candidate==gold,
                missing=None if gold is None else serialized(gold-candidate),extra=None if gold is None else serialized(candidate-gold))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--legacy-root',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    root=args.legacy_root.resolve()
    sha=subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],text=True).strip()
    if sha!=BASE:
        parser.error(f'Expected legacy SHA {BASE}, got {sha}')
    dirty=subprocess.check_output(['git','-C',str(root),'status','--porcelain','--','src','tests/test_russian_grammar.py','pyproject.toml'],text=True)
    if dirty.strip():
        parser.error('Legacy source or regression file modified')
    sys.path.insert(0,str(root/'src'))
    import pymorphy3
    from ah.russian_grammar import analyze
    analyzer=pymorphy3.MorphAnalyzer(lang='ru')
    directory=root/'src/ah/russian_grammar/lexicon'
    frames=load_legacy_frames(directory)
    fixture=Path(__file__).with_name('regressions.tsv')
    records=[]
    for line in fixture.read_text(encoding='utf-8').splitlines():
        node,text=line.split('\t')
        records.append(dict(nodeid='tests/test_russian_grammar.py::'+node,**compare(analyzer,frames,analyze,text)))
    versions={name:importlib.metadata.version(name) for name in ('pymorphy3','pymorphy3-dicts-ru')}
    data=dict(legacy_sha=sha,python=platform.python_version(),platform=platform.platform(),versions=versions,
              data_sha256={str(p.name):hashlib.sha256(p.read_bytes()).hexdigest() for p in (fixture,directory/'bare_government.tsv',directory/'bare_roles.tsv')},
              total=len(records),equal=sum(r['equal'] is True for r in records),different=sum(r['equal'] is False for r in records),
              uncomparable=sum(r['equal'] is None for r in records),records=records)
    args.output.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in data.items() if k!='records'},ensure_ascii=False))
    return int(data['different']>0 or data['uncomparable']>0 or any(not s['arc_equal'] or not s['assignment_equal'] for r in records for s in r['stages']))


if __name__=='__main__':
    raise SystemExit(main())
