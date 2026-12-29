"""Check bounded Montgomery windows and the final complete Edwards additions on raw rows.

The group lemmas used here are the affine Montgomery addition law, inverse points having
the same first coordinate, and completeness of twisted Edwards addition when a is square
and d nonsquare. L is the published prime subgroup order in ERC-2494.
"""
from bound_rows import Form, P, substitute

A,D=168700,168696
MA=2*(A+D)*pow(A-D,-1,P)%P
MB=4*pow(A-D,-1,P)%P
L=2736030358979909402780800718157159386076813972158567259200215660948447373041
IDENTITY=(0,1)


def on_curve(pt):
    x,y=pt
    return (A*x*x+y*y-1-D*x*x*y*y)%P==0


def add(a,b):
    x,y=a
    u,v=b
    t=D*x*y*u*v%P
    return ((x*v+y*u)*pow(1+t,-1,P)%P,(y*v-A*x*u)*pow(1-t,-1,P)%P)


def times(n,pt):
    result=IDENTITY
    while n:
        if n&1:result=add(result,pt)
        pt=add(pt,pt)
        n//=2
    return result


def mont(pt):
    x,y=pt
    u=(1+y)*pow(1-y,-1,P)%P
    return u,u*pow(x,-1,P)%P


def forms(pair):
    return [Form({(w,):1}) for w in pair]


def check_table(b,window,base):
    prefix=window+".mux."
    selects=[b.wire(prefix+f"s[{j}]") for j in range(3)]
    for w in selects:
        assert w in b.known
        x=Form({(w,):1})
        b.equation(x*x-x)
    out=b.pair(window+".out")
    # Collect putative mux wires by name, then use only original equations
    # which determine a scalar after the three Boolean selectors are fixed.
    local={b.wire(n) for n in b.sym if n.startswith(prefix)}
    rows=sorted({i for w in local for i in b.by_wire[w] if
                 all(t in local for mon in b.special[i] for t in mon)})
    point=IDENTITY
    checked=0
    for v in range(8):
        point=add(point,base)
        bits=[(v>>j)&1 for j in range(3)]
        if any(w in b.vals and b.vals[w]!=bit for w,bit in zip(selects,bits)):
            continue
        values=dict(zip(selects,bits))
        if any(values[w]!=bit for w,bit in zip(selects,bits)):
            continue
        for _ in range(len(local)+1):
            size=len(values)
            for i in rows:
                q=substitute(b.special[i],values,P)
                terms=[m for m in q if m]
                if len(terms)==1 and len(terms[0])==1:
                    m,=terms
                    values[m[0]]=-q.get((),0)*pow(q[m],-1,P)%P
                    b.rows_used.add(i)
            if len(values)==size:break
        actual=tuple(b.vals[w] if w in b.vals else values[w] for w in out)
        assert actual==mont(point),"window table does not match base multiples"
        checked+=1
    assert checked>0
    return out,checked


def check_mont_add(b,name,first,second):
    assert b.pair(name+".in1")==first and b.pair(name+".in2")==second
    u,v=forms(first)
    x,y=forms(second)
    result=b.pair(name+".out")
    z,t=forms(result)
    slope=b.f(name+".lamda")
    for q in (slope*(x-u)-(y-v), z-MB*slope*slope+MA+u+x, t-slope*(u-z)+v):
        b.equation(q)
    return result


def check_edwards(b,prefix,first,second):
    assert tuple(b.wire(prefix+"."+n) for n in ("x1","y1"))==first
    assert tuple(b.wire(prefix+"."+n) for n in ("x2","y2"))==second
    x,y=forms(first)
    u,v=forms(second)
    beta,gamma,delta,tau=[b.f(prefix+"."+n) for n in ("beta","gamma","delta","tau")]
    result=tuple(b.wire(prefix+"."+n) for n in ("xout","yout"))
    ox,oy=forms(result)
    for q in (beta-x*v,gamma-y*u,delta-(-A*x+y)*(u+v),tau-beta*gamma,
              (1+D*tau)*ox-beta-gamma,(1-D*tau)*oy-delta-A*beta+gamma):
        b.equation(q)
    return result


def segment(b,name,n):
    base=b.pair_values(b.pair(name+".base"))
    assert on_curve(base) and base!=IDENTITY and times(L,base)==IDENTITY
    unit=base
    lo=hi=2*8**n
    anchor=b.pair(name+".adders[0].in1")
    assert b.pair_values(anchor)==mont(times(lo,base))
    covered=set()
    choices=0
    for i in range(n):
        selected,count=check_table(b,name+f".windows[{i}]",unit)
        choices+=count
        # Two group elements have equal Montgomery u only if they are equal or
        # opposite. These strict integer bounds exclude both modulo the order.
        maximum=8**(i+1)
        assert maximum<lo and hi+maximum<L
        anchor=check_mont_add(b,name+f".adders[{i}]",anchor,selected)
        covered.update(anchor)
        covered.add(b.wire(name+f".adders[{i}].lamda"))
        lo+=8**i
        hi+=maximum
        unit=times(8,unit)
    cv=name+".m2e"
    assert b.pair(cv+".in")==anchor and 0<lo<=hi<L
    u,v=forms(anchor)
    mapped=b.pair(cv+".out")
    x,y=forms(mapped)
    b.equation(x*v-u)
    b.equation(y*(u+1)-(u-1))
    # The nonzero odd-order point has v != 0. The second raw row
    # excludes u == -1 in any legal execution.
    ca=name+".cAdd"
    compensation=tuple(b.wire(ca+"."+k) for k in ("x2","y2"))
    assert on_curve(b.pair_values(compensation))
    result=check_edwards(b,ca,mapped,compensation)
    covered.update(mapped)
    covered.update(result)
    return result,covered,dict(windows=n,checked_selector_cases=choices,
                               last_scalar_lower=str(lo),last_scalar_upper=str(hi))


def fixed_base(b,prefix):
    from check_prime import certificate
    prime_steps=certificate(L)
    assert pow(A,(P-1)//2,P)==1 and pow(D,(P-1)//2,P)==P-1 and A!=D
    known=set()
    info=[]
    points=[]
    for j in range(2):
        name=prefix+f".segments[{j}]"
        n=0
        while name+f".adders[{n}].lamda" in b.sym:n+=1
        assert n>0
        pt,wires,record=segment(b,name,n)
        points.append(pt)
        known.update(wires)
        info.append(record)
    result=check_edwards(b,prefix+".adders[0]",*points)
    assert result==b.pair(prefix+".out")
    known.update(result)
    return known,dict(component=prefix,output_representatives=list(result),segments=info,subgroup_prime_certificate_steps=prime_steps,
                      source_rows=sorted(b.rows_used))
