import argparse
import hashlib
import importlib.metadata
import json
from dataclasses import asdict
from pathlib import Path
import platform
import re
import signal
import subprocess
import sys

from pair_smoke import Morph, PrefixPairs, batch_arcs, complete_assignments, structural_projection
from comparison_support import ROLES, legacy_projection, legacy_projection_before, agreement, summarize, independent_assignments, fixture_bound, EvaluationLimit, corpus_cases, extend_diagnostic_manifest


BASE = 'e8a8f2c28b7366cf0af011ded5ba749f89bcc548'
CASES = {'nomn':'Nom','gent':'Gen','gen1':'Gen','gen2':'Gen','datv':'Dat','accs':'Acc','acc2':'Acc','ablt':'Ins','loct':'Loc','loc1':'Loc','loc2':'Loc','voct':'Voc'}
POS = {'NOUN':'NOUN','NPRO':'PRON','VERB':'VERB','ADJF':'ADJ'}
NUMBERS = {'sing':'Sing','plur':'Plur'}
GENDERS = {'masc':'Masc','femn':'Fem','neut':'Neut'}
PERSONS = {'1per':'1','2per':'2','3per':'3'}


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
        raw_pos = str(tag.POS or '')
        pos = POS.get(raw_pos, raw_pos or 'OTHER')
        if pos == 'NOUN' and any(x in tag.grammemes for x in ('Name','Surn','Patr')):
            pos = 'PROPN'
        person = PERSONS.get(str(tag.person or ''),'3' if pos in ('NOUN','PROPN') else '')
        reading = Morph(parse.normal_form,pos,CASES.get(str(tag.case or ''),''),NUMBERS.get(str(tag.number or ''),''),
                        GENDERS.get(str(tag.gender or ''),''),person,str(tag.transitivity or ''),str(tag),
                        'dictionary' if parse.is_known else 'predicted')
        out.append(reading)
    return tuple(dict.fromkeys(out))


def tokens(text, tokenizer=None):
    surfaces = [m[0] for m in tokenizer.finditer(text)] if tokenizer is not None else re.findall(r'\w+|[^\w\s]',text,flags=re.UNICODE)
    if surfaces and surfaces[-1] in ('.','?','!'):
        return surfaces[:-1], surfaces[-1]
    return surfaces, ''


def serialized(trees):
    return None if trees is None else sorted(sorted(tree) for tree in trees)


def timed_legacy(analyze, text, seconds):
    if not hasattr(signal,'setitimer'):
        raise RuntimeError('Comparison requires POSIX setitimer for a bounded legacy run')
    def expired(*_):
        raise EvaluationLimit('LEGACY_TIMEOUT')
    previous = signal.signal(signal.SIGALRM,expired)
    signal.setitimer(signal.ITIMER_REAL,seconds)
    try:
        fed = []
        result = analyze(text, on_nominal_step=lambda step: fed.append((step.index,step.surface)))
        return result, fed
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        signal.signal(signal.SIGALRM,previous)


def compare(analyzer, frames, analyze, text, limit=200_000, seconds=3, tokenizer=None):
    words, terminal = tokens(text,tokenizer)
    domains = [morphology(analyzer,word) for word in words]
    p = PrefixPairs(frames)
    stages = []
    candidate = frozenset()
    candidate_reason = ''
    for i,domain in enumerate(domains,1):
        p.append(domain)
        batch = batch_arcs(domains[:i],frames)
        stage = dict(prefix=i,arc_equal=p.arcs==batch,pairs=len(p.checked),reading_checks=p.reading_checks)
        try:
            if max(fixture_bound(p.domains,p.arcs),fixture_bound(domains[:i],batch)) > limit:
                raise EvaluationLimit('FIXTURE_PRODUCT_BUDGET')
            inc = complete_assignments(p.domains,p.arcs,('nsubj','obj'))
            ref = complete_assignments(domains[:i],batch,('nsubj','obj'))
            candidate = structural_projection(inc)
            stage.update(status='COMPLETE',assignment_equal=inc==ref,assignments=len(inc))
            candidate_reason = ''
        except EvaluationLimit as exc:
            candidate = None
            candidate_reason = str(exc)
            stage.update(status='UNRESOLVED',assignment_equal=None,assignments=None,reason=candidate_reason)
        try:
            independent = independent_assignments(domains[:i],batch,('nsubj','obj'),limit)
            stage['oracle_equal'] = inc==independent if stage['status']=='COMPLETE' else None
        except EvaluationLimit as exc:
            stage.update(oracle_equal=None,oracle_reason=str(exc))
        stages.append(stage)
    try:
        legacy, fed = timed_legacy(analyze,text,seconds)
        if legacy.source != text:
            gold, reason = None, 'SOURCE_CONTRACT'
        else:
            gold, reason = legacy_projection(legacy,words,terminal,fed)
        before, before_reason = legacy_projection_before(legacy,words,terminal)
        legacy_status, legacy_reason, legacy_probes = legacy.status,legacy.reason,len(legacy.probes)
    except EvaluationLimit as exc:
        gold, reason = None,str(exc)
        before, before_reason, fed = None,reason,[]
        legacy_status, legacy_reason, legacy_probes = 'UNRESOLVED',reason,None
    return dict(text=text,words=words,terminal_ignored_for_syntax=terminal,domains=[[asdict(r) for r in d] for d in domains],
                stages=stages,candidate=serialized(candidate),legacy=serialized(gold),legacy_status=legacy_status,
                legacy_reason=legacy_reason,legacy_probes=legacy_probes,projection_reason=reason,candidate_reason=candidate_reason,
                grammar_words=[surface for _,surface in fed],
                before_outcome=agreement(candidate,before),before_projection_reason=before_reason,
                outcome=agreement(candidate,gold),
                equal=None if candidate is None or gold is None else candidate==gold,
                missing=None if candidate is None or gold is None else serialized(gold-candidate),extra=None if candidate is None or gold is None else serialized(candidate-gold))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--legacy-root',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--corpus',type=Path)
    parser.add_argument('--manifest',type=Path)
    parser.add_argument('--annotation-manifest',type=Path)
    parser.add_argument('--product-limit',type=int,default=200_000)
    parser.add_argument('--legacy-seconds',type=float,default=3)
    args=parser.parse_args()
    if bool(args.corpus)!=bool(args.manifest) or args.product_limit<1 or args.legacy_seconds<=0:
        parser.error('Supply corpus and manifest together and positive limits')
    if args.annotation_manifest and not args.manifest:
        parser.error('Annotation manifest requires diagnostic corpus and manifest')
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
    from ah.russian_grammar.prepositions import TOKEN
    analyzer=pymorphy3.MorphAnalyzer(lang='ru')
    directory=root/'src/ah/russian_grammar/lexicon'
    frames=load_legacy_frames(directory)
    fixture=Path(__file__).with_name('regressions.tsv')
    records=[]
    paths=[fixture,directory/'bare_government.tsv',directory/'bare_roles.tsv',Path(__file__),Path(__file__).with_name('pair_smoke.py'),Path(__file__).with_name('comparison_support.py'),Path(__file__).with_name('evaluation_contract.py')]
    manifest=None
    if args.corpus:
        manifest=json.loads(args.manifest.read_text(encoding='utf-8'))
        paths.extend((args.corpus,args.manifest))
        if args.annotation_manifest:
            paths.append(args.annotation_manifest)
            manifest=extend_diagnostic_manifest(manifest,json.loads(args.annotation_manifest.read_text(encoding='utf-8')))
        cases=corpus_cases(args.corpus,manifest)
    else:
        cases=[('tests/test_russian_grammar.py::'+node,text,['regression']) for node,text in (line.split('\t') for line in fixture.read_text(encoding='utf-8').splitlines())]
    for identity,text,classes in cases:
        try:
            record=compare(analyzer,frames,analyze,text,args.product_limit,args.legacy_seconds,TOKEN)
        except Exception as exc:
            raise RuntimeError(f'Comparison failed for {identity}: {text!r}') from exc
        records.append(dict(nodeid=identity,classes=classes,**record))
    versions={name:importlib.metadata.version(name) for name in ('pymorphy3','pymorphy3-dicts-ru')}
    labels=sorted(set(manifest['classes'] if manifest else ['regression']))
    summary=summarize(records)
    data=dict(legacy_sha=sha,python=platform.python_version(),platform=platform.platform(),versions=versions,
              command=[sys.executable,*sys.argv],limits=dict(product=args.product_limit,legacy_seconds=args.legacy_seconds),
              data_sha256={str(p.name):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
              selection=manifest['status'] if manifest else 'fixed_dev_regressions',
              summary=summary,before_summary=summarize([{'outcome':r['before_outcome']} for r in records]),
              before_after=[{k:r[k] for k in ('nodeid','text','before_outcome','before_projection_reason','outcome','projection_reason')} for r in records],
              by_class_before={label:summarize([{'outcome':r['before_outcome']} for r in records if label in r['classes']]) for label in labels},by_class={label:summarize([r for r in records if label in r['classes']]) for label in labels},records=records)
    args.output.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in data.items() if k!='records'},ensure_ascii=False))
    return int(any(r['outcome'] not in ('MATCH_NONEMPTY','BOTH_EMPTY') or any(s['arc_equal'] is not True or s['assignment_equal'] is not True or s['oracle_equal'] is not True for s in r['stages']) for r in records))


if __name__=='__main__':
    raise SystemExit(main())
