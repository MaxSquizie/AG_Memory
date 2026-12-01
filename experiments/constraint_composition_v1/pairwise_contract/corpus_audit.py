import argparse
import hashlib
import json
import platform
import sys
from pathlib import Path
import unicodedata


BLOBS = {
    'r2.15': {'train':'307280a3ba3bd77ef3334031d718f631ce0d4d80','dev':'a0516848c3db720a9f8758b61d0996340676ed51','test':'d9dc333e50f9d75720beafd8d38419af862f2c1b'},
    'r2.19': {'train':'de392eb8d1a92fe1d12bc2e49c21cb717ae89859','dev':'b2b500840496af292f060eaecd3d49e902434238','test':'e19ad9d56893672e313cb278130eea0ae5a413ae'},
}


def normalize(text):
    text = unicodedata.normalize('NFKC',text).lower().replace('ё','е')
    return ''.join(c for c in text if unicodedata.category(c)[0] not in ('P','Z') and c not in '\t\n\v\f\r\u0085')


def read_corpus(path, expected_blob):
    data=Path(path).read_bytes()
    actual=hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()
    if actual!=expected_blob:
        raise ValueError(f'Unexpected blob {actual} for {path}')
    records={}
    for block in data.decode('utf-8').strip().split('\n\n'):
        meta={line[2:].split(' = ',1)[0]:line[2:].split(' = ',1)[1] for line in block.split('\n') if line.startswith('# ') and ' = ' in line}
        if 'sent_id' not in meta and 'text' not in meta:
            continue
        if 'sent_id' not in meta or 'text' not in meta or meta['sent_id'] in records:
            raise ValueError('Missing or duplicate sentence metadata')
        forms=[]
        for line in block.split('\n'):
            cols=line.split('\t')
            if cols[0].isdigit():
                forms.append([int(cols[0]),cols[1]])
        records[meta['sent_id']]={'text':meta['text'],'tokens':forms}
    return records


def overlap(source,target):
    left={normalize(r['text']) for r in source.values()}
    right={normalize(r['text']) for r in target.values()}
    return dict(source_count=len(source),target_count=len(target),
                matching_source_records=sum(normalize(r['text']) in right for r in source.values()),
                matching_unique_texts=len(left & right),matching_ids=len(set(source)&set(target)))


def audit(old_root,new_root,manifest):
    versions={v:{s:read_corpus(root/f'ru_gsd-ud-{s}.conllu',BLOBS[v][s]) for s in BLOBS[v]} for v,root in [('r2.15',old_root),('r2.19',new_root)]}
    old,new=versions['r2.15'],versions['r2.19']
    if manifest['corpus_git_blob']!=BLOBS['r2.19']['dev']:
        raise ValueError('Unexpected diagnostic corpus')
    selected={i:new['dev'][i] for i in set().union(*map(set,manifest['classes'].values()))}
    return dict(corpus_git_blobs=BLOBS,
                same_split_new_vs_old={s:overlap(new[s],old[s]) for s in old},
                dev_vs_train=overlap(new['dev'],old['train']),dev_vs_test=overlap(new['dev'],old['test']),
                selected_vs_train=overlap(selected,old['train']),selected_vs_test=overlap(selected,old['test']))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--old',type=Path,required=True)
    parser.add_argument('--new',type=Path,required=True)
    parser.add_argument('--manifest',type=Path,default=Path(__file__).with_name('gsd_diagnostic_manifest.json'))
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    report=audit(args.old,args.new,json.loads(args.manifest.read_text(encoding='utf-8')))
    report.update(command=[sys.executable,*sys.argv],python=platform.python_version(),
                  script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  manifest_sha256=hashlib.sha256(args.manifest.read_bytes()).hexdigest())
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':
    main()
