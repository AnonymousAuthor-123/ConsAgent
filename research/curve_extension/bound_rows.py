"""Replay the previous certificate and bind symbolic hints to canonical raw rows."""
import gzip
import json
import sys
from collections import defaultdict
from pathlib import Path

RESEARCH=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(RESEARCH/"context_worker"))
sys.path[:0]=[str(RESEARCH/n) for n in ("inference_rules","counterexample_checker","propagation")]
from algebra import aliases, polynomial, P
from independent_r1cs import read_r1cs
from propagate import substitute


def clean(q):
    return Form({m:c%P for m,c in q.items() if c%P})


class Form(dict):
    def __add__(self,other):
        other=as_form(other)
        q=defaultdict(int,self)
        for m,c in other.items():q[m]+=c
        return clean(q)
    __radd__=__add__
    def __neg__(self):return clean({m:-c for m,c in self.items()})
    def __sub__(self,other):return self+-as_form(other)
    def __rsub__(self,other):return as_form(other)+-self
    def __mul__(self,other):
        q=defaultdict(int)
        for m,c in self.items():
            for n,v in as_form(other).items():q[tuple(sorted(m+n))]+=c*v
        return clean(q)
    __rmul__=__mul__


def as_form(v):
    return v if isinstance(v,Form) else clean({():v})


def key(q):
    if not q:return ()
    scale=pow(q[min(q)],-1,P)
    return tuple(sorted((m,c*scale%P) for m,c in q.items()))


class Bound:
    def __init__(self,raw,prior,symbols,digest,checked=None):
        if checked is None:
            from row_certificate import verified
            record=verified(raw,digest,prior)
            proof=json.loads(prior.read_bytes())
        else:record,proof=checked
        self.previous=record
        self.h,rows=read_r1cs(raw)
        self.rep,ids=aliases(rows,self.h[0])
        assert ids==proof["algebra"]["aliases"]
        self.known={self.rep[w] for w in record["known_wires"]}
        self.vals={int(w):v for e in proof["propagation"]["trace"] if e[0]!="join" for w,v in e[3]}
        with gzip.open(symbols,"rt") as f:
            self.sym={name:int(idx) for _,idx,_,name in (l.strip().split(",",3) for l in f) if int(idx)>0}
        assert all(w<self.h[0] for w in self.sym.values())
        self.polys=[polynomial(r,self.rep) if len(r[0])*len(r[1])<=512 else {} for r in rows]
        self.special=[substitute(q,self.vals,P) for q in self.polys]
        self.index={}
        self.by_wire=defaultdict(list)
        for i,q in enumerate(self.special):
            if q:
                self.index.setdefault(key(q),i)
                for w in {w for m in q for w in m}:self.by_wire[w].append(i)
        self.rows_used=set()

    def wire(self,name):
        return self.rep[self.sym[name]]

    def f(self,name):
        return Form({(self.wire(name),):1})

    def equation(self,q):
        norm=key(substitute(q,self.vals,P))
        if norm:
            if norm not in self.index:raise ValueError("missing raw row: "+str(norm)[:240])
            self.rows_used.add(self.index[norm])

    def pair(self,name):
        return tuple(self.wire(name+f"[{j}]") for j in range(2))

    def pair_values(self,ws):
        return tuple(self.vals[w] for w in ws)
