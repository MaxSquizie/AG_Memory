import json
import resource
import subprocess
import sys
from random import Random
from time import perf_counter
from csp_v4 import CSP, Limit
from checks import star, crossing, mixed
from experiment_v3 import random_small, random_large
from core import Slot
from oracle_v4 import oracle


def independent_pairs(n):
    return [(('V',(),tuple(Slot(0,f'{i}:{j}',f'X{i}') for i in range(n) for j in range(2))),)] + [((f'X{i}',(),()),) for i in range(n) for _ in range(2)]


MEMORY = 256 * 1024**2
SECONDS = 10
BUDGET = 1_000_000


def cases():
    out = {f'star-{n}':star(n) for n in (4,8,12,68,256,1024)}
    out.update(crossing=crossing(),mixed=mixed(),pairs68=independent_pairs(68))
    rng=Random(104)
    for _ in range(100):
        random_small(rng,rng.choice(range(2,7)))
    out.update({f'random-{i}':random_large(rng,rng.choice(range(10,13))) for i in range(12)})
    return out


def worker(name):
    resource.setrlimit(resource.RLIMIT_AS,(MEMORY,MEMORY))
    data=cases()[name]
    t=perf_counter()
    r=CSP(BUDGET,SECONDS).solve(data)
    elapsed=perf_counter()-t
    m=dict(name=name,n=len(data),status=r.status,assignments=r.assignments,solve_ms=round(elapsed*1000,3),**r.metrics)
    t=perf_counter()
    try:
        readings=r.readings()
        m['readings']=len(readings)
        if name.startswith('random') or name in ('crossing','mixed'):
            gold=oracle(data)
            m['oracle']=len(gold)
            m['equal']=gold==readings
    except (Limit,MemoryError):
        m['readings']=None
    m['extraction_and_oracle_ms']=round((perf_counter()-t)*1000,3)
    with open('/proc/self/status') as f:
        m['peak_rss_kib']=int(next(line for line in f if line.startswith('VmHWM:')).split()[1])
    print(json.dumps(m))


if __name__=='__main__':
    if len(sys.argv)>1:
        worker(sys.argv[1])
    else:
        for name in cases():
            try:
                p=subprocess.run([sys.executable,"-S",__file__,name],capture_output=True,text=True,timeout=SECONDS+2,check=True)
                print(p.stdout.strip(),flush=True)
            except (subprocess.TimeoutExpired,subprocess.CalledProcessError) as e:
                print(json.dumps(dict(name=name,status='UNRESOLVED',reason=type(e).__name__)),flush=True)
