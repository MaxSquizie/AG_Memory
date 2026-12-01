import argparse
from collections import Counter
import json
from pathlib import Path
from corpus_audit import read_corpus


LABELS=('UNIQUE','AMBIGUOUS','INCOMPLETE','UNSURE')
LEVELS=('syntax','semantics')


def prepare(corpus,manifest):
    ids=manifest['ids']
    if len(ids)!=50 or len(set(ids))!=50:
        raise ValueError('Expected 50 distinct sentence IDs')
    source=read_corpus(corpus,manifest['corpus_git_blob'])
    mapping={f'a{i:03d}':identity for i,identity in enumerate(ids,1)}
    records=[]
    for case,identity in mapping.items():
        record=source[identity]
        records.append(dict(case_id=case,text=record['text'],tokens=record['tokens'],
                            **{level:dict(label=None,alternatives=[],notes='') for level in LEVELS}))
    return dict(batch_id=manifest['batch_id'],corpus_git_blob=manifest['corpus_git_blob'],annotator_id='',records=records),mapping


def compare_annotations(a,b):
    if not a.get('annotator_id') or not b.get('annotator_id') or a['annotator_id']==b['annotator_id']:
        raise ValueError('Two distinct annotator IDs required')
    if any(a[k]!=b[k] for k in ('batch_id','corpus_git_blob')):
        raise ValueError('Different batches')
    def index(doc):
        rows=doc['records']
        result={r['case_id']:r for r in rows}
        if len(rows)!=50 or set(result)!={f'a{i:03d}' for i in range(1,51)}:
            raise ValueError('Incomplete or duplicate annotation IDs')
        for row in rows:
            for level in LEVELS:
                annotation=row[level]
                label=annotation['label']
                alternatives=annotation['alternatives']
                if label not in LABELS or not isinstance(alternatives,list):
                    raise ValueError(f'Missing annotation: {row["case_id"]} {level}')
                if label=='UNIQUE' and len(alternatives)!=1 or label=='AMBIGUOUS' and len(alternatives)<2:
                    raise ValueError(f'Missing alternatives: {row["case_id"]} {level}')
                if label in ('INCOMPLETE','UNSURE') and not annotation['notes'].strip():
                    raise ValueError(f'Missing uncertainty explanation: {row["case_id"]} {level}')
        return result
    left,right=index(a),index(b)
    if any(left[i][k]!=right[i][k] for i in left for k in ('text','tokens')):
        raise ValueError('Input text or tokens changed')
    output={}
    for level in LEVELS:
        pairs=[(left[i][level]['label'],right[i][level]['label']) for i in left]
        n=len(pairs)
        matrix=Counter(pairs)
        ca,cb=Counter(x for x,_ in pairs),Counter(y for _,y in pairs)
        observed=sum(matrix[x,x] for x in LABELS)/n
        expected=sum(ca[x]*cb[x] for x in LABELS)/(n*n)
        output[level]=dict(total=n,exact_label_agreement=observed,cohen_kappa=(observed-expected)/(1-expected) if expected!=1 else None,
                           counts_a=dict(ca),counts_b=dict(cb),matrix={x:{y:matrix[x,y] for y in LABELS} for x in LABELS},
                           disagreements=[i for i in sorted(left) if left[i][level]['label']!=right[i][level]['label']])
    return output


def write(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def main():
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest='mode',required=True)
    p=sub.add_parser('prepare')
    p.add_argument('--corpus',type=Path,required=True)
    p.add_argument('--manifest',type=Path,default=Path(__file__).with_name('annotation_manifest.json'))
    p.add_argument('--output-dir',type=Path,required=True)
    s=sub.add_parser('score')
    s.add_argument('--a',type=Path,required=True)
    s.add_argument('--b',type=Path,required=True)
    s.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.mode=='prepare':
        template,mapping=prepare(args.corpus,json.loads(args.manifest.read_text(encoding='utf-8')))
        args.output_dir.mkdir(parents=True,exist_ok=False)
        write(args.output_dir/'annotator_A.json',template)
        write(args.output_dir/'annotator_B.json',template)
        write(args.output_dir/'custodian_mapping.json',mapping)
    else:
        write(args.output,compare_annotations(json.loads(args.a.read_text(encoding='utf-8')),json.loads(args.b.read_text(encoding='utf-8'))))


if __name__=='__main__':
    main()
