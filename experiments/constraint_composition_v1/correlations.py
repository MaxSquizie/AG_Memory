from functools import lru_cache
from itertools import combinations
from collections import defaultdict
from core import Slot, domains
from csp_v4 import CSP


def matching(choices, required=False):
    keys = sorted(set().union(*map(set, choices)))
    root = ('V', (), tuple(Slot(0, f's{j}', f'X{j}', required=required) for j in keys))
    return [(root,)] + [tuple((f'X{j}', (), ()) for j in row) for row in choices]


def chain(n):
    return [(i, i+1, n+1+i) for i in range(n)]


def grid(rows, cols):
    white = {(r,c):r*cols+c for r in range(rows) for c in range(cols) if (r+c)%2}
    return [tuple(white[p] for p in ((r-1,c),(r+1,c),(r,c-1),(r,c+1)) if p in white)
            for r in range(rows) for c in range(cols) if not (r+c)%2]


def chain_count(n):
    a,b=1,0
    for _ in range(n):
        a,b=2*a+b,a+b
    return a+b


def matching_count(choices):
    masks=[tuple(1<<j for j in row) for row in choices]
    @lru_cache(None)
    def visit(i,used):
        if i==len(masks):
            return 1
        return sum(visit(i+1,used|bit) for bit in masks[i] if not used&bit)
    return visit(0,0)


def case_agreement():
    return [(('V',domains(number=['sing']), (Slot(0,'subject','NP',domains(case=['nom'],number=['sing'])), Slot(0,'object','NP',domains(case=['acc'])))),
             ('V',domains(number=['plur']), (Slot(0,'subject','NP',domains(case=['nom'],number=['plur'])), Slot(0,'object','NP',domains(case=['acc']))))),
            (('NP',domains(case=['nom'],number=['sing']),()),('NP',domains(case=['acc'],number=['sing']),())),
            (('NP',domains(case=['nom'],number=['plur']),()),('NP',domains(case=['acc'],number=['plur']),()))]


def hall_conflict():
    return matching([(0,1),(0,1),(0,1)])


def cycle_choice():
    return [(('V',(),(Slot(0,'a','A',required=False),Slot(0,'b','B',required=False))),),
            (('A',(),(Slot(1,'b','B',required=False),)),),
            (('B',(),(Slot(2,'a','A',required=False),)),)]


def width(data):
    c=CSP()
    d,factors=c.compile(data,'V')
    if not c.propagate(d,factors):
        return None
    graph={i:set() for i,ds in d.items() if len(ds)>1}
    for f in factors:
        scope=[i for i in f.scope if i in graph and len({f.projection(i,v) for v in d[i]})>1]
        for a,b in combinations(scope,2):
            graph[a].add(b)
            graph[b].add(a)
    upper=0
    while graph:
        i=min(graph,key=lambda i:(sum(b not in graph[a] for a,b in combinations(graph[i],2)),len(graph[i]),i))
        neighbors=graph.pop(i)
        upper=max(upper,len(neighbors))
        for a in neighbors:
            graph[a].remove(i)
            graph[a].update(neighbors-{a})
    return upper
