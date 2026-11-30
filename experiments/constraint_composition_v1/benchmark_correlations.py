import json
import platform
import resource
import subprocess
import sys
from time import perf_counter
from csp_v4 import CSP
from correlations import matching, chain, chain_count, grid, matching_count, width
from checks import star

MEMORY=256*1024**2
SECONDS=10
BUDGET=1_000_000


def cases():
    out={f'chain-{n}':(matching(chain(n)),chain_count(n)) for n in (4,6,8,10,12,16,24)}
    for r,c in ((2,4),(2,8),(2,12),(4,4),(4,6),(4,8),(6,6)):
        choices=grid(r,c)
        out[f'grid-{r}x{c}']=(matching(choices,True),matching_count(choices))
    out['star-1024']=(star(1024),1)
    return out


def worker(name):
    resource.setrlimit(resource.RLIMIT_AS,(MEMORY,MEMORY))
    data,expected=cases()[name]
    t=perf_counter()
    r=CSP(BUDGET,SECONDS).solve(data)
    ms=round((perf_counter()-t)*1000,3)
    assert r.status!='COMPLETE' or r.assignments==expected
    upper=width(data)
    print(json.dumps(dict(name=name,tokens=len(data),width_upper=upper,expected=expected,status=r.status,assignments=r.assignments,solve_ms=ms,peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,address_space_bytes=resource.getrlimit(resource.RLIMIT_AS)[0],**r.metrics)))


if __name__=='__main__':
    if len(sys.argv)>1:
        worker(sys.argv[1])
    else:
        print(json.dumps(dict(python=platform.python_version(),platform=platform.platform(),memory=MEMORY,seconds=SECONDS,budget=BUDGET)),flush=True)
        for name in cases():
            try:
                p=subprocess.run([sys.executable,'-S',__file__,name],capture_output=True,text=True,timeout=SECONDS+5,check=True)
                print(p.stdout.strip(),flush=True)
            except (subprocess.TimeoutExpired,subprocess.CalledProcessError) as e:
                print(json.dumps(dict(name=name,status='UNRESOLVED',reason=type(e).__name__)),flush=True)
