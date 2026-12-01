from collections import Counter, defaultdict
from itertools import product
from math import prod


ROLES = {'subject':'nsubj','object':'obj','attribute':'amod','recipient':'iobj','oblique':'obl','predicate':'root'}


class EvaluationLimit(Exception):
    pass


def legacy_projection(result, words, terminal):
    surfaces = [t.surface for t in result.tokens]
    expected = words + ([terminal] if terminal else [])
    if surfaces != expected:
        return None, 'TOKEN_ALIGNMENT'
    n = len(words)
    trees = set()
    for tree in result.analyses:
        if len(tree) not in {n, len(expected)}:
            return None, 'TREE_ALIGNMENT'
        if len(tree) > n:
            end = tree[n]
            if end.role not in ('punct', 'punctuation') or end.head is None or not 0 <= end.head < n:
                return None, 'UNSUPPORTED_TERMINAL_LINK'
        rows = set()
        for i, link in enumerate(tree[:n]):
            label = 'root' if link.head is None and link.role == 'predicate' else ROLES.get(link.role)
            if not label or (link.head is None) != (label == 'root') or (link.head is not None and (not 0 <= link.head < n or link.head == i)):
                return None, 'UNSUPPORTED_LEGACY_PROJECTION'
            rows.add((i, -1 if link.head is None else link.head, label))
        if sum(h == -1 for _, h, _ in rows) != 1:
            return None, 'INVALID_ROOT_COUNT'
        heads = {d:h for d,h,_ in rows}
        for start in heads:
            seen = set()
            i = start
            while i != -1 and i not in seen:
                seen.add(i)
                i = heads[i]
            if i != -1:
                return None, 'INVALID_LEGACY_CYCLE'
        trees.add(frozenset(rows))
    return frozenset(trees), ''


def agreement(candidate, legacy):
    if candidate is None or legacy is None:
        return 'INCOMPARABLE'
    if not candidate and not legacy:
        return 'BOTH_EMPTY'
    if candidate == legacy:
        return 'MATCH_NONEMPTY'
    if not candidate:
        return 'NEW_EMPTY'
    if not legacy:
        return 'LEGACY_EMPTY'
    return 'DIFFERENT_NONEMPTY'


def summarize(records):
    counts = Counter(r['outcome'] for r in records)
    active = sum(counts[k] for k in ('MATCH_NONEMPTY','DIFFERENT_NONEMPTY','NEW_EMPTY','LEGACY_EMPTY'))
    return dict(total=len(records), outcomes=dict(sorted(counts.items())),
                comparable_nonempty_union=active,
                agreement_nonempty=counts['MATCH_NONEMPTY']/active if active else None,
                agreement_nonempty_over_all=counts['MATCH_NONEMPTY']/len(records) if records else None,
                both_empty=counts['BOTH_EMPTY'], incomparable=counts['INCOMPARABLE'])


def independent_assignments(domains, arcs, required, limit=200_000):
    if not domains:
        return frozenset()
    n = len(domains)
    incoming = defaultdict(list)
    for arc in arcs:
        incoming[arc.dependent].append((arc.dependent_reading, arc))
    options = [incoming[i] + [(j,None) for j,m in enumerate(domain) if m.pos == 'VERB'] for i,domain in enumerate(domains)]
    if any(not v for v in options):
        return frozenset()
    if prod(map(len,options)) > limit:
        raise EvaluationLimit('ORACLE_PRODUCT_BUDGET')
    out = set()
    for row in product(*options):
        ids = tuple(j for j,_ in row)
        roots = [i for i,(_,a) in enumerate(row) if a is None]
        if len(roots) != 1:
            continue
        root, = roots
        if sum(domains[i][j].pos == 'VERB' for i,j in enumerate(ids)) != 1:
            continue
        selected = frozenset(a for _,a in row if a is not None)
        if any(ids[a.head] != a.head_reading for a in selected):
            continue
        cardinality = Counter(a.label for a in selected if a.head == root)
        if any(cardinality[x] != 1 for x in required) or any(cardinality[x] > 1 for x in ('nsubj','obj','iobj')):
            continue
        parents = {a.dependent:a.head for a in selected}
        valid = True
        for i in parents:
            seen = set()
            while i != root and i not in seen:
                seen.add(i)
                i = parents[i]
            if i != root:
                valid = False
                break
        if valid:
            out.add((ids, root, selected))
    return frozenset(out)


def fixture_bound(domains, arcs):
    incoming = Counter(a.dependent for a in arcs)
    return prod(map(len,domains)) * prod(max(1,incoming[i]) for i in range(len(domains)))


def corpus_cases(path, manifest):
    import hashlib
    data = path.read_bytes()
    blob = hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest()
    if blob != manifest['corpus_git_blob']:
        raise ValueError(f'Unexpected corpus blob {blob}')
    blocks = {}
    for block in data.decode('utf-8').strip().split('\n\n'):
        meta = dict(line[2:].split(' = ',1) for line in block.splitlines() if line.startswith('# ') and ' = ' in line)
        if 'sent_id' in meta and 'text' in meta:
            if meta['sent_id'] in blocks:
                raise ValueError('Duplicate corpus ID')
            blocks[meta['sent_id']] = meta['text']
    groups = defaultdict(list)
    for name, ids in manifest['classes'].items():
        if len(set(ids)) != len(ids):
            raise ValueError(f'Duplicate ID within class {name}')
        for identity in ids:
            if identity not in blocks:
                raise ValueError(f'Missing corpus ID {identity}')
            groups[identity].append(name)
    return [(identity, blocks[identity], sorted(names)) for identity,names in sorted(groups.items())]
