"""Positive two-execution propagation over normalized R1CS rows."""
from collections import Counter, defaultdict, deque


def substitute(q, values, prime):
    result = Counter()
    for monomial, coefficient in q.items():
        unknown = []
        for w in monomial:
            if w in values:
                coefficient *= values[w]
            else:
                unknown.append(w)
        result[tuple(unknown)] += coefficient
    return {m: c % prime for m, c in result.items() if c % prime}


class Rules:
    def __init__(self, polys, prime):
        self.p = prime
        self.polys = polys
        self.rules = []
        self.users = defaultdict(list)
        self.bits = {}
        for i, q in enumerate(polys):
            if not q:
                continue
            wires = {w for m in q for w in m}
            self.register("row", i, wires)
            if len(wires) == 1:
                w, = wires
                if set(q) == {(w,), (w,w)} and sum(q.values()) % prime == 0:
                    self.bits[w] = i
        self.packs = []
        self.discover_packs()
        self.signed = []
        self.discover_signed()
        self.discover_zero_tests()

    def register(self, kind, data, wires):
        index = len(self.rules)
        self.rules.append((kind, data))
        for w in wires:
            self.users[w].append(index)

    def discover_packs(self):
        p = self.p
        starts = []
        edges = defaultdict(list)
        seen = set()

        def add(out, digits, rows):
            key = (out, tuple(digits))
            if key in seen or len(digits) < 2 or out in digits or len(set(digits)) != len(digits):
                return
            seen.add(key)
            index = len(self.packs)
            self.packs.append((out, tuple(digits), tuple(rows)))
            self.register("pack", index, {out, *digits})

        for i, q in enumerate(self.polys):
            if not q:
                continue
            if len(q) == 2 and sum(q.values()) % p == 0:
                a,b = sorted(q,key=len)
                if len(a)==1 and len(b)==2 and b[0]==b[1] and b[0] in self.bits and a[0]!=b[0]:
                    starts.append((a[0],(b[0],),(i,)))
            if len(q)<3 or any(len(m)!=1 for m in q):
                continue
            bits = [w for w, in q if w in self.bits]
            other = [w for w, in q if w not in self.bits]
            if len(other)==1 and len(bits)>=2:
                out, = other
                inv = -pow(q[(out,)],-1,p)
                weights = {q[(w,)]*inv%p:w for w in bits}
                digits = [weights.get(pow(2,j,p)) for j in range(len(bits))]
                if len(weights)==len(bits) and None not in digits:
                    add(out,digits,[i])
                    if len(bits)==2:
                        starts.append((out,tuple(digits),(i,)))
            if len(other)==2 and len(bits)==1:
                a,b = other
                if (q[(a,)]+q[(b,)])%p==0:
                    digit, = bits
                    for source,dest in ((a,b),(b,a)):
                        weight = -q[(digit,)]*pow(q[(dest,)],-1,p)%p
                        edges[source,weight].append((dest,digit,i))
        for acc, bits, rows in starts:
            stack = [(acc,bits,rows)]
            while stack:
                end,digits,path = stack.pop()
                more = [(z,b,i) for z,b,i in edges[end,pow(2,len(digits),p)]
                        if i not in path and b not in digits] if len(digits)<=p.bit_length() else []
                if not more or len(self.users[end])>2:
                    add(end,digits,path)
                for z,b,i in more:
                    stack.append((z, digits+(b,),path+(i,)))

    def discover_signed(self):
        upper = {}
        for pack,(w,bits,_) in enumerate(self.packs):
            if 2*((1<<len(bits))-1)<self.p:
                upper[w]=pack
        for i,q in enumerate(self.polys):
            for term in q:
                if len(term)!=1 or term[0] not in upper:
                    continue
                mag=term[0]
                if any(mag in m for m in q if m!=term):
                    continue
                rest={m:c for m,c in q.items() if m!=term}
                signs={w for m in rest if len(m)==2 for w in m if w in self.bits}
                for sign in signs:
                    positive=substitute(rest,{sign:0},self.p)
                    negative=substitute(rest,{sign:1},self.p)
                    if positive and negative=={m:(-v)%self.p for m,v in positive.items()}:
                        deps={w for m in positive for w in m}
                        index=len(self.signed)
                        self.signed.append((mag,sign,deps,i,upper[mag]))
                        self.register("magnitude",index,{mag,*deps})

    def discover_zero_tests(self):
        pairs = {}
        for i,q in enumerate(self.polys):
            if len(q)==1:
                m, = q
                if len(m)==2 and m[0]!=m[1]:
                    pairs[m]=i
        for i,q in enumerate(self.polys):
            if len(q)!=3 or () not in q:
                continue
            out=next((m[0] for m in q if len(m)==1 and (q[m]+q[()])%self.p==0),None)
            product=next((m for m in q if len(m)==2),None)
            if out is None or not product or out in product:
                continue
            for x in product:
                zero_row=pairs.get(tuple(sorted((x,out))))
                if zero_row is not None:
                    self.register("iszero",(out,x,i,zero_row),{out,x})

    def close(self, known, vals, trace, initial=None):
        p=self.p
        queue=deque(range(len(self.rules)) if initial is None else sorted({i for w in initial for i in self.users[w]}))
        queued=set(queue)
        while queue:
            idx=queue.popleft()
            queued.remove(idx)
            kind,data=self.rules[idx]
            gains=[]
            constants={}
            if kind=="row":
                q=substitute(self.polys[data],vals,p)
                if len(q)<=2:
                    linear=[m for m in q if m]
                    if len(linear)==1 and len(linear[0])==1:
                        m=linear[0]
                        constants[m[0]]=-q.get((),0)*pow(q[m],-1,p)%p
                open_terms=[m for m in q if any(w not in known for w in m)]
                if len(open_terms)==1 and len(open_terms[0])==1:
                    gains=list(open_terms[0])
            elif kind=="pack":
                w,digits,_=self.packs[data]
                limit=(1<<len(digits))-1
                if all(b in known for b in digits):
                    gains.append(w)
                if w in known and limit<p:
                    gains.extend(digits)
                if w in vals and vals[w]<=limit<p:
                    constants={b:(vals[w]>>j)&1 for j,b in enumerate(digits)}
                if all(b in vals for b in digits):
                    constants[w]=sum(vals[b]<<j for j,b in enumerate(digits))%p
            elif kind=="magnitude":
                mag,sign,deps,_,_=self.signed[data]
                if deps<=known:
                    gains.append(mag)
            else:
                out,x,_,_=data
                if x in known:
                    gains.append(out)
                if x in vals:
                    constants[out]=int(vals[x]==0)
            added=set(gains)-known
            assigned={w:v for w,v in constants.items() if w not in vals}
            if not added and not assigned:
                continue
            known.update(added)
            known.update(assigned)
            vals.update(assigned)
            trace.append((kind,idx,sorted(added),sorted(assigned.items())))
            for w in sorted(added|assigned.keys()):
                for j in self.users[w]:
                    if j not in queued:
                        queued.add(j)
                        queue.append(j)

    def run(self, initial, outputs):
        known=set(initial)
        vals={}
        trace=[]
        self.close(known,vals,trace)
        stages=[len(set(outputs)-known)]
        joined=set()
        while set(outputs)-known:
            progress=False
            for i,(mag,sign,deps,_,_) in enumerate(self.signed):
                if i in joined or sign in known or not deps<=known:
                    continue
                # If the sign differs across executions, their shared signed
                # value and equal magnitudes force magnitude zero in odd characteristic.
                left=set(known)|{sign}
                right=set(known)|{mag}
                lv=dict(vals)
                rv={**vals,mag:0}
                lt,rt=[],[]
                self.close(left,lv,lt,[sign])
                self.close(right,rv,rt,[mag])
                # A selector held constant often leaves cancelling linear
                # intermediates across adjacent rows of the compiled circuit.
                from algebra import multirow
                specialized=[substitute(q,rv,self.p) for q in self.polys]
                for target, terms in sorted(multirow(specialized,right).items()):
                    if target not in right:
                        rt.append(("span",terms,[target],[]))
                        right.add(target)
                extra={step[2][0] for step in rt if step[0]=="span"}
                if extra:
                    self.close(right,rv,rt,extra)
                gains=(left&right)-known
                if gains:
                    joined.add(i)
                    trace.append(("join",i,sorted(gains),lt,rt))
                    known.update(gains)
                    self.close(known,vals,trace,gains)
                    progress=True
            if not progress:
                break
        stages.append(len(set(outputs)-known))
        return known,trace,stages


def make_proof(h, rows, prior, base):
    from algebra import P, aliases, polynomial
    rep,ids=aliases(rows,h["wires"])
    assert ids==base["aliases"]
    ps=[polynomial(row,rep) if len(row[0])*len(row[1])<=512 else {} for row in rows]
    rules=Rules(ps,P)
    known,trace,stages=rules.run({rep[w] for w in prior},[rep[w] for w in h["outputs"]])
    used=set()
    joins=set()
    def visit(events):
        for kind,idx,_,*tail in events:
            if kind=="join":
                joins.add(idx)
                visit(tail[0])
                visit(tail[1])
            elif kind!="span":
                used.add(idx)
    visit(trace)
    signed=joins|{rules.rules[i][1] for i in used if rules.rules[i][0]=="magnitude"}
    packs={rules.rules[i][1] for i in used if rules.rules[i][0]=="pack"}|{rules.signed[i][4] for i in signed}
    bits={w for j in packs for w in rules.packs[j][1]}|{rules.signed[j][1] for j in signed}
    proof=dict(rules={str(i):rules.rules[i] for i in sorted(used)},
               signed={str(i):[rules.signed[i][j] for j in (0,1,3,4)] for i in sorted(signed)},
               packs={str(i):rules.packs[i] for i in sorted(packs)},
               bits={str(w):rules.bits[w] for w in sorted(bits)},trace=trace)
    return proof,{w for w in range(h["wires"]) if rep[w] in known}
