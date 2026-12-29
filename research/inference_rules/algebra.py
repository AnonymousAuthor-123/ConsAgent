"""Find positive output-determinacy certificates; no assignments or model extraction."""
import hashlib
import json
import math
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from native_pass import HERE, RAW, RESEARCH, save
sys.path.insert(0,str(RESEARCH / "counterexample_checker"))
from canonical_r1cs import P, read


def axpy(left, right, scale):
    for key, val in right.items():
        v = (left.get(key,0) + scale*val) % P
        if v:
            left[key] = v
        else:
            left.pop(key,None)


def polynomial(row, rep):
    a,b,c = row
    out = defaultdict(int)
    for x,v in a.items():
        for y,u in b.items():
            key = tuple(sorted(rep[w] for w in (x,y) if w))
            out[key] += v*u
    for w,v in c.items():
        out[(rep[w],) if w else ()] -= v
    return {k:v%P for k,v in out.items() if v%P}


def aliases(rows, nw):
    parent = list(range(nw))
    ident = parent.copy()
    ids = []
    def root(w):
        while w != parent[w]:
            parent[w] = parent[parent[w]]
            w = parent[w]
        return w
    for i,(a,b,c) in enumerate(rows):
        if len(a)*len(b)+len(c)>12:
            continue
        q = polynomial((a,b,c),ident)
        if len(q)!=2 or any(len(m)!=1 for m in q) or sum(q.values())%P:
            continue
        x,y = (root(m[0]) for m in q)
        if x!=y:
            parent[max(x,y)] = min(x,y)
            ids.append(i)
    return [root(w) for w in ident], ids


def resid(q,known):
    return {m:v for m,v in q.items() if any(w not in known for w in m)}


def products(polys):
    table = defaultdict(list)
    for i,q in enumerate(polys):
        if len(q)!=2 or sum(q.values())%P:
            continue
        u,v = sorted(q,key=len)
        if len(u)==1 and len(v)==2:
            table[v].append((u[0],i))
    return table


def power_chains(table):
    paths = []
    for (x,y),squares in table.items():
        if x!=y:
            continue
        for t,r1 in squares:
            for v,r2 in table.get((t,t),()):
                for z,r3 in table.get(tuple(sorted((x,v))),()):
                    paths.append((x,t,v,z,[r1,r2,r3]))
    return paths


def multirow(polys,known):
    # A bounded sparse row-space search. Dropping a dense combination loses
    # opportunities but never introduces an equation. Coefficients cite raw rows.
    basis = {}
    answers = {}
    ops = 0
    def order(m):
        return len(m),m
    for i,raw in enumerate(polys):
        q = resid(raw,known)
        if not q or len(q)>96:
            continue
        weights = {i:1}
        while q and len(q)<=128 and len(weights)<=128:
            pivot = max(q,key=order)
            if pivot not in basis:
                inv = pow(q[pivot],-1,P)
                basis[pivot]=({k:v*inv%P for k,v in q.items()},
                              {k:v*inv%P for k,v in weights.items()})
                break
            b,rel = basis[pivot]
            scale = -q[pivot]
            axpy(q,b,scale)
            axpy(weights,rel,scale)
            ops+=1
            if ops>=70000:
                break
        if ops>=70000:
            break
    for pivot in sorted(basis,key=order):
        q,weights=basis[pivot]
        for key in sorted(set(q)-{pivot},key=order,reverse=True):
            if key not in basis or key not in q:
                continue
            b,rel=basis[key]
            if len(q)+len(b)>160 or len(weights)+len(rel)>160:
                continue
            scale=-q[key]
            axpy(q,b,scale)
            axpy(weights,rel,scale)
        if len(q)==1 and len(pivot)==1:
            answers[pivot[0]]=sorted(weights.items())
    return answers


def derive(spec, h, rows, initial, seed):
    start=time.monotonic()
    cid=spec["id"]
    rep,alias_rows=aliases(rows,h["wires"])
    known={rep[w] for w in initial}
    usable=[len(a)*len(b)<=512 for a,b,c in rows]
    polys=[polynomial(r,rep) if use else {} for r,use in zip(rows,usable)]
    chains=power_chains(products(polys))
    events=[]
    sources={}
    def capture(label):
        sources[label]=dict(known_wires=sum(r in known for r in rep),
                            open_outputs=[w for w in h["outputs"] if rep[w] not in known])
    def singles():
        changed=True
        while changed:
            changed=False
            for i,p in enumerate(polys):
                q=resid(p,known)
                if len(q)!=1:
                    continue
                m=next(iter(q))
                if len(m)==1:
                    known.add(m[0])
                    events.append(dict(rule="row",wire=m[0],row=i))
                    changed=True
    capture("aliases")
    singles()
    capture("one_row")
    for _ in range(4):
        extra=multirow(polys,known)
        if not extra:
            break
        for w,combo in sorted(extra.items()):
            known.add(w)
            events.append(dict(rule="span",wire=w,terms=combo))
        singles()
    capture("row_span")
    if math.gcd(5,P-1)==1:
        while True:
            ready=[c for c in chains if c[3] in known and c[0] not in known]
            if not ready:
                break
            for x,t,v,z,ids in ready:
                if x in known:
                    continue
                events.append(dict(rule="power5",wire=x,middle=[t,v],result=z,rows=ids))
                known.add(x)
            singles()
    capture("power5")
    return dict(id=cid,sha256=spec["sha256"],seed=seed,
                initial=sorted(initial),aliases=alias_rows,events=events,stages=sources,
                skipped_dense_rows=usable.count(False),power_chains=len(chains),
                seconds=round(time.monotonic()-start,3))


def solve(spec, inputs_only=False):
    cid=spec["id"]
    path=RAW/(cid+".r1cs")
    assert hashlib.sha256(path.read_bytes()).hexdigest()==spec["sha256"]
    h,rows=read(path)
    initial={0,*h["inputs"]}
    if not inputs_only:
        initial.update(json.loads((HERE/"native"/cid/"advanced.json").read_text())["known"])
    result=derive(spec,h,rows,initial,"inputs" if inputs_only else "native")
    sources=result["stages"]
    folder=HERE/("from-inputs" if inputs_only else "algebra")
    folder.mkdir(exist_ok=True)
    save(folder/(cid+".json"),result)
    return cid,len(sources["row_span"]["open_outputs"]),len(sources["power5"]["open_outputs"])


if __name__=="__main__":
    import concurrent.futures
    data=json.loads((HERE/"selection.json").read_text())["selected"]
    if len(sys.argv)>1:
        print([solve(r,True) for r in data if r["id"] in sys.argv[1:]],flush=True)
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=4) as pool:
            for answer in pool.map(solve,data):
                print(answer,flush=True)
