from itertools import chain

from .modal_regions import _phrases
from .morphology import CASE_EQUIVALENTS, from_tag
from .nominal_groups import _groups
from .prepositions import DASHES
from .rules import known_forms
from .utterances import _linked, _root


def _aligned(tree, prep, case):
    root = _root(tree)
    subjects = [i for i, link in enumerate(tree) if link.role == 'subject' and link.head == root]
    if len(subjects) != 1 or tree[root].scope:
        return
    case = CASE_EQUIVALENTS.get(case, case)
    for i, link in enumerate(tree):
        if link.role != 'preposition' or link.lemma != prep:
            continue
        governor = link.head
        if governor != root and not (tree[governor].role == 'infinitive' and tree[governor].head == root
                                     and tree[governor].controller == subjects[0]):
            continue
        if any(child.role == 'governed' and child.head == i and CASE_EQUIVALENTS.get(child.case, child.case) == case
               for child in tree):
            yield root, subjects[0], i


def parallel(tokens, parse, budget):
    from .parser import Link

    words = tuple(token.surface.casefold() for token in tokens)
    for dash in range(2, len(tokens) - 2):
        if words[dash] not in DASHES:
            continue
        for pp in _phrases(tokens, words, dash + 1):
            if pp.end != len(tokens):
                continue
            for start in range(2, dash):
                cut = start - int(words[start - 1] == ',')
                for subject in _groups(tokens[:dash], start, budget, bare_cases=('nomn',)):
                    if subject.end != dash:
                        continue
                    for left in parse(tokens[:cut]):
                        for host, actor, source in _aligned(left, pp.prep, pp.case):
                            tags = [tag for lemma, tag in known_forms(tokens[subject.noun].surface)
                                    if lemma == subject.lemma and tag.case == 'nomn' and tag.POS in ('NOUN', 'NPRO')]
                            for tag in tags:
                                links = dict(enumerate(left)) | dict(subject.extra) | dict(pp.links)
                                links[subject.noun] = Link('parallel_subject', subject.lemma, host, 'ELL.PP.SUBJ',
                                                           'nomn', ellipsis_source=actor, morphology=from_tag(tag))
                                links[pp.start] = Link('preposition', pp.prep, subject.noun, 'ELL.PP.REMNANT',
                                                       ellipsis_source=source)
                                links[pp.noun] = Link('governed', pp.lemma, pp.start, 'P1', pp.case)
                                links[dash] = Link('punctuation', words[dash], subject.noun, 'ELL.PUNCT')
                                if cut < start:
                                    links[cut] = Link('punctuation', ',', subject.noun, 'ELL.PUNCT')
                                yield tuple(links[i] for i in range(len(tokens)))


def trees(tokens, parse, budget):
    from .parser import Link

    yield from parallel(tokens, parse, budget)
    for i in range(2, len(tokens) - 1):
        if tokens[i].surface not in DASHES | {':'} or not any(
                tag.POS == 'ADJS' and 'Apro' in tag for token in tokens[:i] for _, tag in known_forms(token.surface)):
            continue
        for left in parse(tokens[:i]):
            root = _root(left)
            if not any(lemma == left[root].lemma and tag.POS == 'ADJS' and 'Apro' in tag and 'Ques' not in tag
                       for lemma, tag in known_forms(tokens[root].surface)):
                continue
            right = tokens[i + 1:]
            for tree in chain(parse(right), parallel(right, parse, budget)):
                links, _, child = _linked(left, tree, range(i), range(i + 1, len(tokens)), 'clause_complement',
                                          'CONTENT.ILLUSTRATION', 'elaboration')
                links[i] = Link('punctuation', tokens[i].surface, child, 'UTT.SEP')
                yield tuple(links[j] for j in range(len(tokens)))


def confirmation(tokens, tree, i, text):
    from .parser import _span_label
    from .probe import Probe

    link = tree[i]
    if link.rule == 'CONTENT.ILLUSTRATION':
        anchor = _span_label(tokens, link.head)
        return Probe(f'Какое сказуемое вводит пояснение к слову «{anchor}»?', (_span_label(tokens, i),), text)
    if link.rule == 'ELL.PP.REMNANT':
        source = tree[link.ellipsis_source].head
        actor = link.head
        host = tree[actor].head
        predicate = ' '.join(tokens[j].surface for j in sorted({source, host}))
        phrase = _span_label(tokens, actor)
        return Probe(f'Какое сказуемое из первой части подразумевается в части со словом «{phrase}»?',
                     (predicate,), text)
