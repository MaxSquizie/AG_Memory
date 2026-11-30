import json
import platform
import resource
import subprocess
import sys
from itertools import islice
from time import perf_counter
from separators import SeparatorSolver
from csp_v4 import CSP, Limit
from correlations import matching, chain, chain_count, grid, matching_count, hall_conflict
from checks import star
from core import Slot


MEMORY=256*1024**2
SECONDS=10
BUDGET=1_000_000


def pairs(n):
    return [(('V',(),tuple(Slot(0,f'{i}:{j}',f'X{i}') for i in range(n) for j in range(2))),)] + [((f'X{i}',(),()),) for i in range(n) for _ in range(2)]


def names():
    return [f'chain-{n}' for n in (4,8,16,32,68,128,256,512,1024)] + [f'grid-{r}x{c}' for r,c in ((2,4),(2,8),(2,12),(4,4),(4,6),(4,8),(6,6))] + ['star-1024','pairs-68','hall']


def case(name):
    if name.startswith('chain-'):
        n=int(name.split('-')[1])
        return matching(chain(n)), lambda:chain_count(n)
    if name.startswith('grid-'):
        shape=tuple(map(int,name.split('-')[1].split('x')))
        choices=grid(*shape)
        return matching(choices,True), lambda:matching_count(choices)
    if name=='hall':
        return hall_conflict(),lambda:0
    if name=='star-1024':
        return star(1024),lambda:1
    return pairs(68),lambda:2**68


def rss():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def worker(name):
    resource.setrlimit(resource.RLIMIT_AS,(MEMORY,MEMORY))
    data,oracle=case(name)
    before=rss()
    t=perf_counter()
    r=SeparatorSolver(BUDGET,SECONDS).solve(data)
    solve_ms=(perf_counter()-t)*1000
    count_rss=rss()
    out=dict(name=name,status=r.status,count=r.count,exists=r.exists,solve_ms=round(solve_ms,3),rss_before_kib=before,rss_after_count_kib=count_rss,address_space_bytes=resource.getrlimit(resource.RLIMIT_AS)[0],**r.metrics)
    if r.count is not None:
        t=perf_counter()
        try:
            supports,work=r.supports(BUDGET,SECONDS)
            out.update(support_status='COMPLETE',support_values=sum(map(len,supports.values())),support_steps=work)
        except (Limit,MemoryError):
            out.update(support_status='UNRESOLVED')
        out.update(support_ms=round((perf_counter()-t)*1000,3),rss_after_support_kib=rss())
        t=perf_counter()
        stats={}
        try:
            prefix=list(islice(r.enumerate(BUDGET,SECONDS,stats),3))
            out.update(enumeration_status='PREFIX',enumerated=len(prefix),enumeration_metrics=stats)
        except (Limit,MemoryError):
            out.update(enumeration_status='UNRESOLVED')
        out.update(enumeration_ms=round((perf_counter()-t)*1000,3),rss_after_prefix_kib=rss())
        expected=oracle()
        out.update(expected=expected,equal=r.count==expected)
        assert r.count==expected
        if name=='hall':
            c=CSP()
            d,f=c.compile(data,'V')
            assert c.propagate(d,f)
            out['hall_domains_after_gac']={i:[v.relation for v in ds] for i,ds in d.items()}
    print(json.dumps(out))


if __name__=='__main__':
    if len(sys.argv)>1:
        worker(sys.argv[1])
    else:
        print(json.dumps(dict(python=platform.python_version(),platform=platform.platform(),memory=MEMORY,seconds=SECONDS,budget=BUDGET)),flush=True)
        for name in names():
            try:
                p=subprocess.run([sys.executable,'-S',__file__,name],capture_output=True,text=True,timeout=3*SECONDS+5,check=True)
                print(p.stdout.strip(),flush=True)
            except (subprocess.TimeoutExpired,subprocess.CalledProcessError) as e:
                print(json.dumps(dict(name=name,status='UNRESOLVED',reason=type(e).__name__)),flush=True)
