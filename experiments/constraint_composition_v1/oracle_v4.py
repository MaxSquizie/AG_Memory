from itertools import product
from boundary import Reading


def independent_unify(a,b):
    keys = sorted({k for k,_ in a+b})
    result = []
    for k in keys:
        groups = [v for name,v in a+b if name == k]
        pool = {x for group in groups for x in group}
        common = frozenset(x for x in pool if all(x in group for group in groups))
        if not common:
            return None
        result.append((k,common))
    return tuple(result)


def oracle(data,root_kind='V'):
    results = set()
    for variants in product(*data):
        for root,(kind,root_features,_) in enumerate(variants):
            if kind != root_kind:
                continue
            children = [i for i in range(len(data)) if i != root]
            slots = [(h,s) for h,(_,_,ss) in enumerate(variants) for s in dict.fromkeys(ss)]
            required = {s for _,s in slots if s.required}
            options = []
            for i in children:
                k,f,_ = variants[i]
                options.append([(h,s,g) for h,s in slots if h!=i and s.kind==k and (g:=independent_unify(f,s.constraints)) is not None])
            for chosen in product(*options):
                used = {s for _,s,_ in chosen}
                if len(used)!=len(children) or not required<=used:
                    continue
                parent = {i:h for i,(h,_,_) in zip(children,chosen)}
                reachable = {root}
                while True:
                    extended = reachable | {i for i,h in parent.items() if h in reachable}
                    if extended == reachable:
                        break
                    reachable = extended
                if len(reachable) != len(data):
                    continue
                results.add(Reading(tuple(sorted([(root,root_features)]+[(i,g) for i,(_,_,g) in zip(children,chosen)])),frozenset((h,s.relation,i) for i,(h,s,_) in zip(children,chosen))))
    return frozenset(results)
