from math import sqrt


ROLES = {'subject':'nsubj','object':'obj','attribute':'amod','recipient':'iobj','oblique':'obl','predicate':'root'}


def legacy_projection(result, words, terminal, fed):
    surfaces = [t.surface for t in result.tokens]
    expected = words + ([terminal] if terminal else [])
    if surfaces != expected:
        return None, 'TOKEN_ALIGNMENT'
    if terminal and terminal not in ('.', '!', '?'):
        return None, 'TERMINAL_CONTRACT'
    if list(fed) != list(enumerate(words)):
        return None, 'GRAMMAR_WORDS_CONTRACT'
    n = len(fed)
    trees = set()
    for tree in result.analyses:
        if len(tree) != n:
            return None, 'TREE_ALIGNMENT'
        rows = set()
        for i, link in enumerate(tree):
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


def legacy_projection_before(result, words, terminal):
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



def wilson(successes, total):
    if not total:
        return None
    if not 0 <= successes <= total:
        raise ValueError('invalid binomial counts')
    z = 1.959963984540054
    p = successes / total
    scale = 1 + z*z/total
    center = (p+z*z/(2*total))/scale
    radius = z*sqrt(p*(1-p)/total+z*z/(4*total*total))/scale
    return [max(0.0,center-radius),min(1.0,center+radius)]
