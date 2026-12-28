"""Check local positive properties for the variable-base and non-native circuits."""
from bound_rows import Form, P
from fixed_base import A,D,MA,MB,forms,check_mont_add


def bit(b,w):
    v=Form({(w,):1})
    b.equation(v*v-v)


def packed(b,component,n):
    digits=[b.wire(component+f".out[{j}]") for j in range(n)]
    for w in digits:bit(b,w)
    total=sum(((1<<j)*Form({(w,):1}) for j,w in enumerate(digits)),Form())
    b.equation(total-b.f(component+".in"))
    return digits


def strict_bits(b,component,known):
    raw=packed(b,component+".n2b",254)
    assert b.wire(component+".n2b.in") in known
    cc=component+".aliasCheck.compConstant"
    parts=[]
    for j in range(127):
        lo,hi=raw[2*j:2*j+2]
        assert [lo,hi]==[b.wire(cc+f".in[{2*j+k}]") for k in (0,1)]
        x,y=forms((lo,hi))
        ct=((P-1)>>(2*j))&3
        # Interpolate the four entries of the comparison on Boolean pairs.
        # A lower digit contributes +2^j, a greater digit 2^128 - 2^j.
        table=[(1<<j) if i<ct else (1<<128)-(1<<j) if i>ct else 0 for i in range(4)]
        c0,c1,c2,c3=table
        part=b.f(cc+f".parts[{j}]")
        b.equation(part-(c0+(c1-c0)*x+(c2-c0)*y+(c3-c2-c1+c0)*x*y))
        parts.append(part)
    b.equation(sum(parts,Form())-b.f(cc+".sout"))
    assert b.wire(cc+".sout")==b.wire(cc+".num2bits.in")
    small=packed(b,cc+".num2bits",135)
    assert b.vals[small[127]]==0 and 127*(1<<128)<1<<135<P
    # The sum is a multiple of 2^128 plus a signed value of magnitude <2^127.
    # Its sign is the sign of the highest unequal digit, so bit 127 excludes >p-1.
    return set(raw)


def doubles_ed(b,known):
    proved=set()
    assert pow(D,(P-1)//2,P)==pow((-D)%P,(P-1)//2,P)==P-1
    for i in (1,2,3):
        prefix=f"main.dbl{i}.adder."
        x,y=[b.f(prefix+n) for n in ("x1","y1")]
        assert all(b.wire(prefix+n) in known|proved for n in ("x1","y1"))
        assert all(b.wire(prefix+n+"1")==b.wire(prefix+n+"2") for n in ("x","y"))
        beta,gamma,delta,tau=[b.f(prefix+n) for n in ("beta","gamma","delta","tau")]
        ox,oy=[b.f(prefix+n) for n in ("xout","yout")]
        for q in (beta-x*y,gamma-x*y,delta-(-A*x+y)*(x+y),tau-beta*gamma,
                  ox*(1+D*tau)-beta-gamma,oy*(1-D*tau)-delta-A*beta+gamma):
            b.equation(q)
        # tau=(xy)^2. Neither +d nor -d is a square, even for off-curve inputs.
        proved.update(b.wire(prefix+n) for n in ("beta","gamma","delta","tau","xout","yout"))
    return proved


def variable_doubles(b,prefix,known):
    z=prefix+".zeropoint."
    x,flag,inv=[b.f(z+k) for k in ("in","out","inv")]
    assert b.wire(z+"in") in known
    b.equation(x*flag)
    b.equation(flag+x*inv-1)
    source=b.pair(prefix+".p")
    assert source[0]==b.wire(z+"in") and set(source)<=known
    e=prefix+".segments[0].e2m"
    sx,sy=b.pair(e+".in")
    X,Y=forms((sx,sy))
    ox,oy=forms(source)
    gx=5299619240641551281634865583518297030282874472190772894086521144482721001553
    gy=16950150798460657717958625567821834550301663161624707787222815936182638968203
    b.equation(X-ox-(gx-ox)*flag)
    b.equation(Y-oy-(gy-oy)*flag)
    pair=b.pair(e+".out")
    u,v=forms(pair)
    b.equation(u*(1-Y)-(1+Y))
    b.equation(v*X-u)
    # X is nonzero on either zero-test branch. Y=1 contradicts the first row.
    # At the first double, v=0 implies u=0, contradicting its tangent equation.
    proved={sx,sy,*pair,b.wire(z+"out")}
    nodes=[]
    j=0
    while prefix+f".segments[0].bits[{j}].doubler.lamda" in b.sym:
        nodes.append(prefix+f".segments[0].bits[{j}].doubler")
        j+=1
    nodes.append(prefix+".doublers[0]")
    first_base=pair
    for n in nodes:
        assert b.pair(n+".in")==pair
        u,v=forms(pair)
        sq=b.f(n+".x1_2")
        m=b.f(n+".lamda")
        pair=b.pair(n+".out")
        h,k=forms(pair)
        for q in (sq-u*u,m*(2*MB*v)-(3*sq+2*MA*u+1),
                  h-MB*m*m+MA+2*u,k-m*(u-h)+v):
            b.equation(q)
        # For each valid tangent step, f'(h) + 2 B m k = (h-u)^2,
        # where f(t)=t^3+A*t^2+t. If k=0 and h=u then k=-v, impossible.
        # Thus k=0 implies f'(h)!=0, and the next tangent row requires k!=0.
        proved.update((*pair,b.wire(n+".lamda"),b.wire(n+".x1_2")))
    first=prefix+".segments[0].bits[0]"
    double=b.pair(nodes[0]+".out")
    # If 2P had the same u as P, the double formula would give -v, and
    # the raw secant equation would require +v. The first tangent forces v!=0.
    add_inputs=[b.pair(first+".adder."+k) for k in ("in1","in2")]
    assert set(add_inputs)=={first_base,double}
    summed=check_mont_add(b,first+".adder",*add_inputs)
    proved.update(summed)
    proved.add(b.wire(first+".adder.lamda"))
    return proved,dict(first_conversion=list(b.pair(e+".out")),tangent_steps=len(nodes),
                       last_double=list(pair),first_secant=list(summed))


def tangent_identity():
    # Replay the polynomial identity used in the induction, eliminating u^2,
    # k, h and the product 2*B*m*v with the three raw tangent rows.
    u,m=Form({(1,):1}),Form({(2,):1})
    h=MB*m*m-MA-2*u
    fprime=lambda x:3*x*x+2*MA*x+1
    assert not (fprime(h)+2*MB*m*m*(u-h)-fprime(u)-(h-u)*(h-u))


def infinity_branch(b):
    p="main.ecadd[1]."
    f=lambda k:b.f(p+k)
    assert b.wire(p+"aIsInfinity")==b.wire("main.ecadd[0].isInfinity")
    assert b.wire(p+"aIsInfinity") in b.known and b.vals[b.wire(p+"bIsInfinity")]==0
    a,z=f("aIsInfinity"),f("bIsInfinity")
    for q in (f("ab0")-a*z,f("ab_non0")-(1-a)*(1-z),f("inverse")-f("ab_non0")*f("anegb"),
              f("isInfinity")-f("ab0")-f("inverse")+f("ab0")*f("inverse")):
        b.equation(q)
    out=[]
    for j in range(2):
        for i in range(7):
            suffix=f"[{j}][{i}]"
            first,second=f("a"+suffix),f("b"+suffix)
            assert b.wire(p+"b"+suffix)==b.wire("main.c"+suffix) and b.wire(p+"b"+suffix) in b.known
            t0,t1,t2=[f(f"tmp[{k}]"+suffix) for k in range(3)]
            b.equation(t1-t0-a*(second-t0))
            b.equation(t2-t1-z*(first-t1))
            b.equation(f("out"+suffix)-t2-f("isInfinity")*(first-t2))
            assert b.wire(p+"out"+suffix)==b.wire("main.out"+suffix)
            out.append(b.sym["main.out"+suffix])
    assert b.wire(p+"isInfinity")==b.wire("main.isInfinity")
    out.append(b.sym["main.isInfinity"])
    assert set(out)==set(range(1,b.h[1]+1))
    return dict(when="main.ecadd[0].isInfinity == 1",proved_outputs=sorted(out),
                coordinates="main.c",isInfinity=0)


def coordinate_bounds(b):
    prefix="main.ecadd[1].add"
    target=[]
    for j in range(2):
        coord=[]
        for i in range(7):
            n=prefix+f".range_check.range_checks[{j}][{i}]"
            packed(b,n,55)
            w=b.wire(n+".in")
            assert w==b.wire(prefix+f".out[{j}][{i}]")
            coord.append(w)
        target.append(coord)
    lt="main.ecadd[1].x_equal.lt[0]"
    modulus=sum(b.vals[b.wire(lt+f".b[{i}]")]<<(55*i) for i in range(7))
    assert modulus.bit_length()==381
    # Inspect direct aliases to a comparator input in the bound symbols.
    # A zero result here does not exclude an indirect constraint.
    direct=[]
    for n in b.sym:
        if not n.endswith(".a[0]"):continue
        start=n[:-2]
        if all(start+str(i)+"]" in b.sym for i in range(7)):
            ws=[b.wire(start+str(i)+"]") for i in range(7)]
            if ws in target and ".lt[" in n:direct.append(n)
    return dict(limbs_per_coordinate=7,bits_per_limb=55,integer_width=385,
                modulus=str(modulus),modulus_bits=381,direct_lt_a_aliases=direct)


def signature_gate(b):
    def zero(n):
        x,o,inv=[b.f(n+"."+k) for k in ("in","out","inv")]
        b.equation(x*o)
        b.equation(o+x*inv-1)
    for n in ("main.leftRightValid","main.iz","main.isValid"):
        zero(n+".isz")
        assert b.wire(n+".out")==b.wire(n+".isz.out")
    n="main.isValid"
    delta=b.f(n+".in[0]")-b.f(n+".in[1]")
    q=b.f(n+".isz.in")
    try:b.equation(q-delta)
    except ValueError:b.equation(q+delta)
    zero("main.isCcZero")
    assert b.wire("main.isCcZero.in")==b.wire("main.compConstant.out") in b.known
    assert b.vals[b.wire(n+".in[1]")]==3 and b.wire(n+".out")==b.wire("main.valid")
    b.equation(b.f(n+".in[0]")-sum((b.f(k+".out") for k in ("main.leftRightValid","main.iz","main.isCcZero")),Form()))
    # Every zero test returns a bit. If isCcZero is zero the remaining sum is <=2.
    return dict(when="main.compConstant.out != 0",output="main.valid",value=0)
