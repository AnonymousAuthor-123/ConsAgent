"""Replay row certificates from a second binary parser, without the search implementation."""
import hashlib
import json
import math
import sys
from collections import Counter
from native_pass import HERE, RAW, RESEARCH

sys.path.insert(0,str(RESEARCH/"counterexample_checker"))
from independent_r1cs import P, read_r1cs


def check(spec, receipt, extension=None, raw_dir=RAW, *, include_known=False):
    if not __debug__:
        raise RuntimeError("certificate replay requires enabled checks")
    path=raw_dir/(spec["id"]+".r1cs")
    assert receipt["id"]==spec["id"] and receipt["sha256"]==spec["sha256"]==hashlib.sha256(path.read_bytes()).hexdigest()
    (n,o,pi,priv),rows=read_r1cs(path)
    inputs=set(range(o+1,o+pi+priv+1))|{0}
    if receipt["seed"]=="native":
        native=json.loads((HERE/"native"/spec["id"]/"advanced.json").read_text())
        assert native["sha256"]==spec["sha256"] and native["outputs"]==list(range(1,o+1))
        inputs.update(native["known"])
    else:
        assert receipt["seed"]=="inputs"
    assert sorted(inputs)==receipt["initial"]
    parent=list(range(n))
    def root(i):
        while i!=parent[i]:
            i=parent[i]
        return i
    def coeffs(row,lookup):
        assert 0<=row<len(rows)
        a,b,c=rows[row]
        terms=Counter()
        for i,x in a.items():
            for j,y in b.items():
                mon=tuple(sorted(lookup(w) for w in (i,j) if w!=0))
                terms[mon]+=x*y
        for i,x in c.items():
            terms[(lookup(i),) if i else ()]-=x
        return {m:v%P for m,v in terms.items() if v%P}
    for row in receipt["aliases"]:
        p=coeffs(row,lambda w:w)
        assert len(p)==2 and all(len(k)==1 for k in p) and sum(p.values())%P==0
        x,y=sorted(root(m[0]) for m in p)
        parent[y]=x
    roots=[root(w) for w in range(n)]
    known={roots[i] for i in inputs}
    cache={}
    def poly(i):
        if i not in cache:
            cache[i]=coeffs(i,roots.__getitem__)
        return cache[i]
    def exact_product(row,left,right,out):
        p=poly(row)
        m=tuple(sorted((left,right)))
        return set(p)=={m,(out,)} and (p[m]+p[(out,)])%P==0
    for event in receipt["events"]:
        w=event["wire"]
        assert 0<w<n and roots[w]==w and w not in known
        if event["rule"]=="power5":
            t,v=event["middle"]
            z=event["result"]
            a,b,c=event["rows"]
            assert z in known and math.gcd(5,P-1)==1
            assert exact_product(a,w,w,t) and exact_product(b,t,t,v) and exact_product(c,w,v,z)
        else:
            assert event["rule"] in ("row","span")
            combo=event["terms"] if event["rule"]=="span" else [(event["row"],1)]
            total=Counter()
            for i,a in combo:
                for mon,b in poly(i).items():
                    if not all(k in known for k in mon):
                        total[mon]+=a*b
            assert {mon for mon,val in total.items() if val%P}=={(w,)}
        known.add(w)
    remaining=[i for i in range(1,o+1) if roots[i] not in known]
    assert remaining==receipt["stages"]["power5"]["open_outputs"]
    steps=Counter(e["rule"] for e in receipt["events"])
    if extension is not None:
        assert extension["sha256"]==receipt["sha256"] and extension["id"]==receipt["id"]
        expected_base="algebra" if receipt["seed"]=="native" else "from-inputs"
        assert extension["base"]==expected_base
        upper={}
        ordered=sorted(extension["bounds"].items(),key=lambda item:item[1][1]["rule"]!="bool")
        for key,(limit,proof) in ordered:
            w=int(key)
            assert 0<w<n and roots[w]==w
            p=poly(proof["row"])
            if proof["rule"]=="bool":
                assert set(p)=={(w,),(w,w)} and sum(p.values())%P==0 and limit==1
            else:
                assert proof["rule"]=="pack" and (w,) in p and all(len(m)==1 for m in p)
                coef=pow(p[(w,)],-1,P)
                total=0
                for m,c in p.items():
                    if m!=(w,):
                        assert upper.get(m[0])==1
                        total+=(-coef*c)%P
                assert total==limit and 0<=limit<P
            upper[w]=limit
        for e in extension["events"]:
            rule=e["rule"]
            if rule=="radix":
                q={m:c for m,c in poly(e["row"]).items() if any(v not in known for v in m)}
                assert all(len(m)==1 for m in q) and sorted(m[0] for m in q)==e["wires"]
                assert 0<e["scale"]<P
                terms=[]
                for (wire,),c in q.items():
                    value=(c*e["scale"])%P
                    terms.append((abs(value if value<=P//2 else value-P),upper[wire]))
                bound=0
                for weight,width in sorted(terms):
                    assert weight>bound
                    bound+=weight*width
                assert bound<P
                known.update(e["wires"])
            else:
                assert rule in ("row","span")
                w=e["wire"]
                assert 0<w<n and w not in known and roots[w]==w
                pairs=e["terms"] if rule=="span" else [(e["row"],1)]
                combined=Counter()
                for i,a in pairs:
                    for m,c in poly(i).items():
                        combined[m]+=a*c
                assert {m for m,c in combined.items() if c%P and any(v not in known for v in m)}=={(w,)}
                known.add(w)
            steps[rule]+=1
        remaining=[i for i in range(1,o+1) if roots[i] not in known]
        assert remaining==extension["open_outputs"]
    result=dict(id=spec["id"],sha256=spec["sha256"],seed=receipt["seed"],
                open_outputs=remaining,proved_outputs=o-len(remaining),outputs=o,
                status="UNIQUE" if not remaining else "OPEN",
                verified_steps=dict(steps))
    if include_known:
        result["known_wires"]=[w for w in range(n) if roots[w] in known]
    return result


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("checks require normal Python mode")
    selected=json.loads((HERE/"selection.json").read_text())["selected"]
    if sys.argv[1:]==["--closed-only"]:
        summary=json.loads((HERE/"results.json").read_text())
        closed={r["id"] for r in summary["cases"] if r["verdict"]=="UNIQUE"}
        verified=set()
        for s in selected:
            cid=s["id"]
            if cid not in closed:
                continue
            original=json.loads((HERE/"from-inputs"/(cid+".json")).read_text())
            extension=json.loads((HERE/"radix-from-inputs"/(cid+".json")).read_text())
            assert original["seed"]=="inputs"
            verdict=check(s,original,extension,HERE/"inputs")
            assert verdict["status"]=="UNIQUE"
            verified.add(cid)
            print(cid,verdict["status"],verdict["proved_outputs"],verdict["sha256"])
        assert verified==closed and verified
        sys.exit(0)
    for label in ("algebra","from-inputs"):
        folder=HERE/label
        if not folder.is_dir():
            continue
        results=[check(s,json.loads((folder/(s["id"]+".json")).read_text())) for s in selected
                 if (folder/(s["id"]+".json")).exists()]
        if label=="algebra":
            assert len(results)==len(selected)
        (HERE/(label+"-replay.json")).write_text(json.dumps(results,indent=2))
        print(label,[(r["id"],r["status"],r["proved_outputs"]) for r in results])
        extended=HERE/("radix-"+label)
        if extended.is_dir():
            final=[check(s,json.loads((folder/(s["id"]+".json")).read_text()),
                         json.loads((extended/(s["id"]+".json")).read_text())) for s in selected
                   if (extended/(s["id"]+".json")).exists()]
            if label=="algebra":
                assert len(final)==len(selected)
            (HERE/("radix-"+label+"-replay.json")).write_text(json.dumps(final,indent=2))
            print("radix-"+label,[(r["id"],r["status"]) for r in final])
