"""Compose checked Boolean packing bounds with row-space and radix uniqueness."""
import concurrent.futures
import json
import sys
from collections import defaultdict
from algebra import HERE, RAW, P, read, aliases, polynomial, resid, multirow, save


def ranges(polys):
    bounds={}
    for i,q in enumerate(polys):
        if len(q)==2 and sum(q.values())%P==0:
            m,sq=sorted(q,key=len)
            if len(m)==1 and sq==m+m:
                bounds[m[0]]=(1,dict(rule="bool",row=i))
    bits=set(bounds)
    for i,q in enumerate(polys):
        if not q or any(len(m)!=1 for m in q):
            continue
        ts=[w for w, in q if w not in bits]
        if len(ts)!=1:
            continue
        w=ts[0]
        scale=-pow(q[(w,)],-1,P)
        limit=sum((scale*c)%P for m,c in q.items() if m!=(w,))
        if limit<P and (w not in bounds or limit<bounds[w][0]):
            bounds[w]=(limit,dict(rule="pack",row=i))
    return bounds


def injective(q,bounds):
    if not 2<=len(q)<=255 or any(len(m)!=1 or m[0] not in bounds for m in q):
        return None
    # Both signs are permitted. Each higher digit must dominate every possible
    # lower-digit difference, and the largest total difference must not wrap.
    for start in sorted(q,key=lambda m:min(q[m],P-q[m]))[:4]:
        factor=pow(q[start],-1,P)
        weighted=[]
        for (w,),c in q.items():
            a=factor*c%P
            weighted.append((min(a,P-a),w))
        span=0
        for magnitude,w in sorted(weighted):
            if magnitude<=span:
                break
            span+=magnitude*bounds[w][0]
            if span>=P:
                break
        else:
            return factor
    return None


def derive_bounds(spec,seed,base,h,rows):
    cid=spec["id"]
    rep,alias_ids=aliases(rows,h["wires"])
    assert alias_ids==base["aliases"]
    known={rep[w] for w in base["initial"]}|{e["wire"] for e in base["events"]}
    polys=[polynomial(r,rep) if len(r[0])*len(r[1])<=512 else {} for r in rows]
    bounds=ranges(polys)
    events=[]
    while True:
        start=len(known)
        for i,p in enumerate(polys):
            q=resid(p,known)
            if len(q)==1:
                m=next(iter(q))
                if len(m)==1:
                    known.add(m[0])
                    events.append(dict(rule="row",row=i,wire=m[0]))
            else:
                scale=injective(q,bounds)
                if scale is not None:
                    wires=sorted(w for w, in q)
                    known.update(wires)
                    events.append(dict(rule="radix",row=i,wires=wires,scale=scale))
        if len(known)!=start:
            continue
        extra=multirow(polys,known)
        for w,combo in sorted(extra.items()):
            known.add(w)
            events.append(dict(rule="span",wire=w,terms=combo))
        if not extra:
            break
    return dict(id=cid,sha256=spec["sha256"],base=seed,bounds=bounds,events=events,
                open_outputs=[w for w in h["outputs"] if rep[w] not in known])


def run(spec,seed):
    cid=spec["id"]
    base=json.loads((HERE/seed/(cid+".json")).read_text())
    h,rows=read(RAW/(cid+".r1cs"))
    result=derive_bounds(spec,seed,base,h,rows)
    folder=HERE/("radix-"+seed)
    folder.mkdir(exist_ok=True)
    save(folder/(cid+".json"),result)
    return cid,len(result["open_outputs"])


if __name__=="__main__":
    batch=json.loads((HERE/"selection.json").read_text())["selected"]
    if len(sys.argv)>1:
        print([run(s,"from-inputs") for s in batch if s["id"] in sys.argv[1:]])
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=4) as pool:
            print(list(pool.map(run,batch,["algebra"]*len(batch))))
