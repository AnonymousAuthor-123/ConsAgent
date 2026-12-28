"""Small, source-bound equation views. These views never update the proof kernel."""
from collections import defaultdict, deque
from functools import lru_cache
from math import gcd


def wire(w):
    return f"w{w}"


def intervals(ids):
    groups = []
    for n in sorted(set(ids)):
        if groups and n == groups[-1][1] + 1:
            groups[-1][1] = n
        else:
            groups.append([n,n])
    return ",".join(str(a) if a == b else f"{a}-{b}" for a,b in groups)


def variables(poly):
    return {w for mon in poly for w in mon}


def expression(poly, prime):
    parts = []
    for mon,c in sorted(poly.items(), key=lambda item:(not item[0], item[0])):
        c = c % prime
        if not c:
            continue
        if c > prime//2:
            c -= prime
        ws = "*".join(wire(w) for w in mon)
        term = ws if ws and abs(c)==1 else str(abs(c)) + ("*"+ws if ws else "")
        parts.append(("- " if c<0 else "+ ") + term)
    text=" ".join(parts).removeprefix("+ ")
    return ("-"+text[2:] if text.startswith("- ") else text) or "0"


def multiply(a,b,p):
    out = defaultdict(int)
    for m,x in a.items():
        for n,y in b.items():
            out[tuple(sorted(m+n))] += x*y
    return {m:c%p for m,c in out.items() if c%p}


class EquationView:
    def __init__(self, header, rows):
        self.p = int(header["prime"])
        self.outputs = set(header["outputs"])
        self.inputs = set(header["inputs"])
        self.raw = rows
        self.paths = {}
        self.rep = list(range(header["wires"]))
        graph = defaultdict(list)
        polynomials = []
        for i,(a,b,c) in enumerate(rows):
            if len(a)*len(b)>768 or len(c)>768:
                polynomials.append(None)
                continue
            terms = defaultdict(int)
            for x,v in a.items():
                for y,u in b.items():
                    terms[tuple(sorted(w for w in (x,y) if w))] += v*u
            for x,v in c.items():
                terms[(x,) if x else ()] -= v
            q = {m:k%self.p for m,k in terms.items() if k%self.p}
            polynomials.append(q)
            if len(q)==2 and all(len(m)==1 for m in q) and sum(q.values())%self.p==0:
                x,y = (m[0] for m in q)
                graph[x].append((y,i))
                graph[y].append((x,i))
        seen = set()
        for w in graph:
            if w in seen:
                continue
            group = {w}
            stack = [w]
            while stack:
                for v,_ in graph[stack.pop()]:
                    if v not in group:
                        group.add(v)
                        stack.append(v)
            seen.update(group)
            root = min(group, key=lambda v:(v not in self.inputs,v not in self.outputs,v))
            queue = deque([root])
            visited = {root}
            while queue:
                u = queue.popleft()
                for v,i in graph[u]:
                    if v not in visited:
                        visited.add(v)
                        self.rep[v] = root
                        self.paths[v] = (u,i)
                        queue.append(v)
        self.inputs = {self.rep[w] for w in self.inputs}
        self.q = []
        self.support = []
        self.incident = defaultdict(list)
        self.bits = {}
        self.packs = {}
        products=defaultdict(list)
        for i,poly in enumerate(polynomials):
            if poly is None:
                q = None
                ws = {self.rep[w] for lc in rows[i] for w,c in lc.items() if w and c}
            else:
                combined = defaultdict(int)
                for mon,v in poly.items():
                    combined[tuple(sorted(self.rep[w] for w in mon))] += v
                q = {m:c%self.p for m,c in combined.items() if c%self.p}
                ws = variables(q)
                if len(ws)==1 and len(q)==2:
                    w = next(iter(ws))
                    if set(q)=={(w,), (w,w)} and sum(q.values())%self.p==0:
                        self.bits.setdefault(w,i)
                if len(q)==2 and sum(q.values())%self.p==0:
                    out,mon=sorted(q,key=len)
                    if len(out)==1 and len(mon)==2:
                        products[mon].append((out[0],i))
            self.q.append(q)
            self.support.append(ws)
            for w in ws:
                self.incident[w].append(i)
        for i,q in enumerate(self.q):
            if not q or len(q)<3 or any(len(m)!=1 for m in q):
                continue
            packed = [w for (w,) in q if w not in self.bits]
            if len(packed)!=1:
                continue
            w = packed[0]
            scale = -pow(q[(w,)],-1,self.p)
            weights = {v*scale%self.p:b for (b,),v in q.items() if b!=w}
            digits = [weights.get(1<<j) for j in range(len(q)-1)]
            if all(b is not None for b in digits):
                self.packs[i] = w,digits
        self.products=products

    def alias_ids(self,w):
        result=set()
        while w in self.paths:
            w,i=self.paths[w]
            result.add(i)
        return result

    def sources(self,i):
        refs={i}
        for lc in self.raw[i]:
            for w,c in lc.items():
                if c:
                    refs.update(self.alias_ids(w))
        return refs

    def isolate(self,i,w):
        q=self.q[i]
        if not q or (w,) not in q or any(w in m for m in q if m!=(w,)):
            return None
        scale=-pow(q[(w,)],-1,self.p)
        return {m:c*scale%self.p for m,c in q.items() if m!=(w,)}

    def bit_accumulator(self, first, shared):
        """Recognize a Boolean square seed followed by exact weighted additions."""
        if first not in self.bits:
            return None
        for acc, seed_row in self.products.get((first, first), ()):
            digits = [first]
            used = {first, acc}
            source_rows = self.sources(seed_row)
            while acc not in shared and len(digits) <= self.p.bit_length():
                candidates = []
                weight = pow(2, len(digits), self.p)
                for row in self.incident[acc]:
                    q = self.q[row]
                    if not q or len(q) != 3 or any(len(m) != 1 for m in q):
                        continue
                    others = self.support[row] - {acc}
                    bits = others & self.bits.keys()
                    if len(bits) != 1 or others & used:
                        continue
                    digit, = bits
                    following, = others - bits
                    if ((q[(acc,)] + q[(following,)]) % self.p == 0 and
                            (q[(digit,)] + weight * q[(following,)]) % self.p == 0):
                        candidates.append((row, digit, following))
                if len(candidates) != 1:
                    break
                row, digit, acc = candidates[0]
                digits.append(digit)
                used.update((digit, acc))
                source_rows.update(self.sources(row))
            if acc in shared and len(digits) >= 2:
                return acc, digits, source_rows
        return None

    def packed_equation(self, output, bits):
        n = len(bits)
        successive = all(v == bits[0] + j for j, v in enumerate(bits))
        digits = f"w({bits[0]}+j)" if successive else "b[j]"
        no_wrap = (1 << n) - 1 < self.p
        item = dict(equation=f"{wire(output)} = sum(j=0..{n-1}, 2^j * {digits})",
                    boolean_rows=intervals(set().union(*(self.sources(self.bits[b]) for b in bits))),
                    max_unsigned_sum_below_field_modulus=no_wrap)
        if not successive:
            item["bit_wires_in_weight_order"] = bits
        if no_wrap:
            item["canonical_range"] = [0, str((1 << n) - 1)]
        return item

    def build(self, target, known):
        p=self.p
        shared={self.rep[w] for w in known} | self.inputs
        focus=self.rep[target]
        def score(i,w):
            ws=self.support[i]
            return (not bool(ws & shared), self.bits.get(w)==i,len(ws-shared),len(ws),i)

        # Resolve short exact expressions for shared boundary wires only.
        # Every substitution uses an invertible scalar coefficient.
        def expand(w,ancestors=frozenset()):
            leaf={(w,):1},set()
            if w in self.inputs or w in ancestors or len(ancestors)>=5:
                return leaf
            options=[]
            for i in self.incident[w]:
                if len(self.support[i])<=6 and self.support[i]-{w}<=shared:
                    rhs=self.isolate(i,w)
                    if rhs is not None and not (variables(rhs)&ancestors):
                        options.append((len(variables(rhs)-self.inputs),len(rhs),i,rhs))
            for _,__,i,rhs in sorted(options,key=lambda t:t[:3])[:2]:
                result=defaultdict(int)
                refs=self.sources(i)
                substitutions={v:expand(v,ancestors|{w}) for v in variables(rhs)}
                for mon,c in rhs.items():
                    term={():c}
                    for v in mon:
                        sub,source=substitutions[v]
                        term=multiply(term,sub,p)
                        refs.update(source)
                    for m,k in term.items():
                        result[m]+=k
                result={m:c%p for m,c in result.items() if c%p}
                if len(result)<=8 and max(map(len,result),default=0)<=4 and w not in variables(result):
                    return result,refs
            return leaf

        @lru_cache(maxsize=32)
        def boundary(w):
            rhs,refs=expand(w)
            if not refs:
                return dict(wire=wire(w),meaning="shared declared input" if w in self.inputs else "shared symbolic value")
            return dict(wire=wire(w),equation=f"{wire(w)} = {expression(rhs,p)}",rows=intervals(refs))

        def describe(i,anchor):
            q=self.q[i]
            ws=self.support[i]
            refs=self.sources(i)
            if i in self.packs:
                z,bits=self.packs[i]
                item=self.packed_equation(z,bits)
            elif len(ws)==1 and self.bits.get(anchor)==i:
                item=dict(equation=f"{wire(anchor)} in {{0, 1}}")
            elif q is not None and len(q)<=10:
                factor=1
                key=(anchor,)
                if q.get(key)==p-1 or (q.get(key) is None and next(iter(q.values()),1)>p//2):
                    factor=-1
                left={m:factor*c%p for m,c in q.items() if not set(m)<=shared}
                right={m:-factor*c%p for m,c in q.items() if set(m)<=shared}
                if left and right:
                    eq=f"{expression(left,p)} = {expression(right,p)}"
                else:
                    rhs=self.isolate(i,anchor)
                    eq=f"{wire(anchor)} = {expression(rhs,p)}" if rhs is not None else f"{expression(q,p)} = 0"
                item=dict(equation=eq)
            else:
                item=dict(equation=f"A[{i}] * B[{i}] = C[{i}]",display="factored original row; request rows for coefficients")
            item.update(row=i,rows=intervals(refs))
            return item

        neighbors=sorted(self.incident[focus],key=lambda i:score(i,focus))
        ids=neighbors[:3]
        related=[]
        others=sorted(set().union(*(self.support[i] for i in ids))-shared-{focus}) if ids else []
        for w in others[:4]:
            candidates=[i for i in self.incident[w] if i not in ids and i not in related]
            if candidates:
                # Prefer a packed range or a relation to a shared wire.
                related.append(min(candidates,key=lambda i:(i not in self.packs,score(i,w))))
            if len(related)>=2:
                break
        shared_used=set().union(*(self.support[i] & shared for i in ids+related)) if ids else set()
        equations=[describe(i,focus) for i in ids]
        for i in related:
            anchor=min(self.support[i]-shared,default=focus)
            equations.append(describe(i,anchor))
        upstream=None
        accumulator = self.bit_accumulator(focus, shared)
        if accumulator:
            end, digits, refs = accumulator
            shared_used = {end}
            packed = self.packed_equation(end, digits)
            packed["rows"] = intervals(refs)
            equations = [describe(self.bits[focus],focus), packed]
        elif not shared_used and ids:
            # Walk through open wires only. A path establishes incidence, not
            # a proof that every intermediate on that path must be unique.
            queue=deque([focus])
            previous={focus:None}
            visited_rows=set()
            nearest=None
            while queue and len(visited_rows)<12000:
                w=queue.popleft()
                for square,r1 in self.products.get((w,w),())[:4]:
                    chains=[(square,2,[r1])]
                    while chains:
                        end,degree,chain=chains.pop()
                        if end in shared:
                            if upstream is None or gcd(degree,p-1)==1:
                                upstream=(w,end,degree,chain)
                            continue
                        if len(chain)>=4:
                            continue
                        for pair,d in [((end,end),degree*2),(tuple(sorted((w,end))),degree+1)]:
                            for z,i in self.products.get(pair,())[:4]:
                                if i not in chain and z!=w:
                                    chains.append((z,d,chain+[i]))
                if upstream and gcd(upstream[2],p-1)==1:
                    break
                for i in self.incident[w]:
                    if i in visited_rows:
                        continue
                    visited_rows.add(i)
                    if nearest is None and self.support[i]&shared:
                        nearest=(w,i)
                    for z in sorted(self.support[i]-shared):
                        if z not in previous:
                            previous[z]=(w,i)
                            queue.append(z)
            def path_to(w):
                path=[]
                while previous[w] is not None:
                    w,i=previous[w]
                    path.append(i)
                return list(reversed(path))
            if upstream:
                w,z,d,chain=upstream
                equations.append(dict(equation=f"{wire(w)}^{d} = {wire(z)}",
                    rows=intervals(set().union(*(self.sources(i) for i in chain))),
                    product_rows=chain,incidence_path_from_target=path_to(w),gcd_exponent_p_minus_1=gcd(d,p-1)))
                shared_used.add(z)
            elif nearest:
                w,i=nearest
                if i not in ids+related:
                    equations.append(dict(**describe(i,w),incidence_path_from_target=path_to(w)))
                shared_used.update(self.support[i]&shared)
        chosen=sorted(shared_used,key=lambda w:(w in self.inputs,w))[:6]
        open_wires=sorted(set().union(*(self.support[i]-shared for i in ids))) if ids else []
        packs=[i for i in ids+related if i in self.packs]
        if accumulator:
            if packed["max_unsigned_sum_below_field_modulus"]:
                need=f"Use the certified Boolean rows and the no-wrap bound to show the shared packed value fixes {wire(focus)}."
            else:
                need=f"The packed sum can reach the field modulus. Do additional original rows restrict its integer range or otherwise force {wire(focus)} to agree?"
        elif upstream:
            w,z,d,_=upstream
            need=(f"Justify that the power relation fixes {wire(w)} from shared {wire(z)}, then propagate toward {wire(target)}."
                  if gcd(d,p-1)==1 else f"Which further original constraints distinguish the possible roots for {wire(w)} or make {wire(target)} independent of that choice?")
        elif any(not ((1<<len(self.packs[i][1]))-1<p) for i in packs):
            need="Can additional original rows rule out modular wraparound in this bit decomposition and force the target bit to agree?"
        elif any(len(self.support[i]-shared)==2 and self.q[i] and all(len(m)<=1 for m in self.q[i]) for i in ids):
            need="Do certified bounds or another independent equation force the two open terms in the affine relation to have a unique target value?"
        else:
            need=f"Which remaining original relations force {wire(focus)} to agree for two executions sharing the displayed boundary?"
        return dict(target=wire(target),target_representative=wire(focus),target_alias_rows=intervals(self.alias_ids(target)),
                    field_modulus=str(p),shared_boundary=[boundary(w) for w in chosen],
                    shared_wire_ids=intervals(shared_used),equations=equations,
                    open_wire_ids_in_focus_rows=intervals(open_wires),obligation=need,
                    total_incident_rows=len(neighbors),shown_incident_rows=len(ids),
                    scope="Output-local preview. Row numbers are zero-based. Equalities are modulo the field prime; range bounds use canonical representatives.")
