from experiment_v3 import *


def star(n):
    return [(('V', (), tuple(Slot(0, f'r{i}', f'X{i}') for i in range(1,n+1))),)] + [((f'X{i}', (), ()),) for i in range(1,n+1)]


def crossing():
    return [(('V', (), (Slot(0,'first','A'), Slot(0,'second','B'))),), (('A', (), (Slot(1,'third','C'),)),), (('B', (), ()),), (('C', (), ()),)]


def mixed():
    return [(('V', (), (Slot(0,'first','A'), Slot(0,'second','B'))),), (('A', (), (Slot(1,'third','C',required=False),)),), (('B', (), (Slot(2,'third','C',required=False),)),), (('C', (), ()),)]


if __name__ == '__main__':
    for name,data in [('star-68',star(68)),('crossing',crossing()),('mixed',mixed())]:
        for k in (1,2,3,None):
            m,r=run(data,k)
            print(name,k,m,flush=True)
    rng=Random(104)
    for sizes, count in [(range(2,7),100),(range(10,13),12)]:
        totals=defaultdict(int); loss=defaultdict(int); nodes=defaultdict(int); maxw=defaultdict(int); limits=defaultdict(int); nonempty=amb=0; derivloss=0
        for i in range(count):
            n=rng.choice(sizes)
            data=(random_small if count==100 else random_large)(rng,n)
            gold=tree_oracle(data)
            w={r:widths(r) for r in gold}
            nonempty+=bool(gold); amb+=len(gold)>1
            derivloss+=sum(a<b for a,b in w.values())
            for k in (1,2,3,None):
                m,r=run(data,k,200_000)
                nodes[k]+=m['nodes']; maxw[k]=max(maxw[k],m['max_intervals'])
                totals[k]+=len(r); loss[k]+=len(gold-r)
                if m['status']=='UNRESOLVED' and m['work']>=200_000:
                    limits[k]+=1
                    continue
                assert r==frozenset(x for x in gold if k is None or w[x][1]<=k),(i,n,k,len(r),len(gold))
        print('random',count,'nonempty',nonempty,'amb',amb,'derivation_gap',derivloss,'readings',dict(totals),'loss',dict(loss),'nodes',dict(nodes),'maxwidth',dict(maxw),'budget',dict(limits),flush=True)
