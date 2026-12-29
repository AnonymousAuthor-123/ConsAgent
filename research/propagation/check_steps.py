"""Replay positive equality steps using raw rows from the independent binary reader."""
from collections import Counter
from functools import lru_cache


def verify_steps(binary_rows, wires, base, known_wires, proof, p):
    if not __debug__:
        raise RuntimeError("positive proof checks must be enabled")
    roots=list(range(wires))
    def root(w):
        while w!=roots[w]:
            w=roots[w]
        return w
    def normalize(i,lookup):
        assert type(i) is int and 0<=i<len(binary_rows)
        a,b,c=binary_rows[i]
        t=Counter()
        for x,u in a.items():
            for y,v in b.items():
                t[tuple(sorted(lookup(w) for w in (x,y) if w))]+=u*v
        for w,v in c.items():
            t[(lookup(w),) if w else ()]-=v
        return clean(t)
    def clean(q):
        return {m:c%p for m,c in q.items() if c%p}
    for row in base["aliases"]:
        q=normalize(row,lambda w:w)
        assert len(q)==2 and all(len(m)==1 for m in q) and sum(q.values())%p==0
        a,b=sorted(root(m[0]) for m in q)
        roots[b]=a
    reps=[root(w) for w in range(wires)]
    @lru_cache(None)
    def poly(i):
        return normalize(i,reps.__getitem__)
    @lru_cache(None)
    def bit(w):
        q=poly(proof["bits"][str(w)])
        assert set(q)=={(w,), (w,w)} and sum(q.values())%p==0
    @lru_cache(None)
    def pack(idx):
        out,digits,rows=proof["packs"][str(idx)]
        digit_set=set(digits)
        assert len(digit_set)==len(digits)>=2 and out not in digit_set and rows
        for w in digits:
            bit(w)
        # Eliminate the accumulator from the end back toward its Boolean digits.
        form={(out,):1}
        for row in reversed(rows):
            candidates=[m for m in form if len(m)==1 and m[0] not in digit_set]
            assert len(candidates)==1
            pivot,=candidates
            q=poly(row)
            assert pivot in q and all(pivot[0] not in m for m in q if m!=pivot)
            factor=-form[pivot]*pow(q[pivot],-1,p)%p
            total=Counter(form)
            for m,c in q.items():
                if len(m)==2 and m[0]==m[1] and m[0] in digit_set:
                    m=(m[0],)
                total[m]+=factor*c
            form=clean(total)
        assert form=={(w,):pow(2,j,p) for j,w in enumerate(digits)}
        return out,digits,(1<<len(digits))-1
    def replace(q,vals):
        total=Counter()
        for m,c in q.items():
            rest=[]
            for w in m:
                if w in vals:
                    c=c*vals[w]%p
                else:
                    rest.append(w)
            total[tuple(rest)]+=c
        return clean(total)
    @lru_cache(None)
    def signed(idx):
        mag,sign,row,packing=proof["signed"][str(idx)]
        w,_,bound=pack(packing)
        assert mag==w and 2*bound<p and p%2==1
        bit(sign)
        assert sign!=mag
        q=poly(row)
        assert (w,) in q and all(w not in m for m in q if m!=(w,))
        rest={m:c for m,c in q.items() if m!=(w,)}
        plus=replace(rest,{sign:0})
        minus=replace(rest,{sign:1})
        assert plus
        assert all((plus.get(m,0)+minus.get(m,0))%p==0 for m in plus.keys()|minus.keys())
        return mag,sign,{v for m in plus for v in m}
    def replay(events,known,vals):
        for kind,idx,gains,*tail in events:
            if kind=="join":
                mag,sign,deps=signed(idx)
                assert deps<=known and mag in known and len(tail)==2
                left=known|{sign}
                right=known|{mag}
                replay(tail[0],left,dict(vals))
                replay(tail[1],right,{**vals,mag:0})
                assert set(gains)<=left&right
                known.update(gains)
                continue
            assigned=dict(tail[0])
            if kind=="span":
                assert len(gains)==1 and not assigned
                combined=Counter()
                for row,c in idx:
                    for m,b in replace(poly(row),vals).items():
                        combined[m]+=b*c
                open_terms={m for m in clean(combined) if any(w not in known for w in m)}
                assert open_terms=={(gains[0],)}
            else:
                rule,data=proof["rules"][str(idx)]
                assert kind==rule
                allowed=set()
                values={}
                if kind=="row":
                    q=replace(poly(data),vals)
                    for w in gains:
                        assert {m for m in q if any(v not in known for v in m)}=={(w,)}
                        allowed.add(w)
                    for w,v in assigned.items():
                        assert (w,) in q and set(q)<={(w,),()} and (q[(w,)]*v+q.get((),0))%p==0
                        values[w]=v
                elif kind=="pack":
                    w,bs,limit=pack(data)
                    if set(bs)<=known:allowed.add(w)
                    if w in known and limit<p:allowed.update(bs)
                    if w in vals and vals[w]<=limit<p:
                        values.update((b,(vals[w]>>j)&1) for j,b in enumerate(bs))
                    if set(bs)<=vals.keys():values[w]=sum(vals[b]*(1<<j) for j,b in enumerate(bs))%p
                elif kind=="magnitude":
                    w,_,deps=signed(data)
                    if deps<=known:allowed.add(w)
                else:
                    assert kind=="iszero"
                    out,x,r1,r2=data
                    q=poly(r1)
                    assert x!=out and set(poly(r2))=={tuple(sorted((out,x)))}
                    prod,=[m for m in q if len(m)==2]
                    assert x in prod and set(q)=={prod,(),(out,)} and (q[(out,)]+q[()])%p==0
                    if x in known:allowed.add(out)
                    if x in vals:values[out]=int(vals[x]==0)
                assert set(gains)<=allowed and all(values.get(w)==v and 0<=v<p for w,v in assigned.items())
            known.update(gains)
            known.update(assigned)
            vals.update(assigned)
    known={reps[w] for w in known_wires}
    replay(proof["trace"],known,{})
    return {w for w in range(wires) if reps[w] in known}
