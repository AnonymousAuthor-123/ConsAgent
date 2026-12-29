"""Recognize and replay a strict BN254 radix-4 comparison against p-1."""
import hashlib
import sys
from collections import Counter
from pathlib import Path

RESEARCH = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RESEARCH / "context_worker"), str(RESEARCH / "counterexample_checker")]
from canonical_r1cs import read
from independent_r1cs import P, read_r1cs
from residual import EquationView


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pack_descriptor(view, row):
    wire, digits = view.packs[row]
    return dict(row=row, wire=wire, digits=digits, boolean_rows=[view.bits[b] for b in digits])


def candidates(view, known, target):
    shared = {view.rep[w] for w in known} | view.inputs
    target = view.rep[target]
    for row, (source, digits) in view.packs.items():
        if len(digits) != 254 or source not in shared:
            continue
        digit_set = set(digits)
        outputs = [i for i, (w, bs) in view.packs.items()
                   if i != row and set(bs) <= digit_set and (w in view.outputs or w == target)]
        if target not in {source, *digits} and all(view.packs[i][0] != target for i in outputs):
            continue
        for acc_row, (acc, small) in view.packs.items():
            if len(small) != 135:
                continue
            guard = next((i for i in view.incident[small[127]] if set(view.q[i] or {}) == {(small[127],)}), None)
            if guard is None:
                continue
            for total_row in view.incident[acc]:
                total = view.isolate(total_row, acc)
                if not total or len(total) != 127 or any(len(m) != 1 or c != 1 for m,c in total.items()):
                    continue
                tiles = set(m[0] for m in total)
                parts = []
                for lo, hi in zip(digits[::2], digits[1::2]):
                    options = []
                    for i in set(view.incident[lo]) & set(view.incident[hi]):
                        others = view.support[i] - {lo, hi}
                        if len(others) == 1 and others <= tiles:
                            w, = others
                            if view.isolate(i,w) is not None:
                                options.append((i,w))
                    if len(options) != 1:
                        break
                    i, w = options[0]
                    parts.append(dict(row=i, wire=w))
                if len({part["wire"] for part in parts}) == 127:
                    yield dict(aliases=sorted(i for _,i in view.paths.values()),
                               source=pack_descriptor(view,row), parts=parts, sum_row=total_row,
                               comparison=pack_descriptor(view,acc_row), zero_row=guard,
                               projections=[pack_descriptor(view,i) for i in outputs])


class CheckedRows:
    """Reconstruct all selected polynomials directly from the second R1CS reader."""

    def __init__(self, header, rows, alias_rows):
        count, outs, pubs, privs = header
        self.rows = rows
        self.rep = list(range(count))
        self.inputs = set(range(1 + outs, 1 + outs + pubs + privs))
        outputs = set(range(1, 1 + outs))
        priorities = [(w not in self.inputs, w not in outputs, w) for w in range(count)]

        def root(w):
            while self.rep[w] != w:
                self.rep[w] = self.rep[self.rep[w]]
                w = self.rep[w]
            return w

        for i in alias_rows:
            q = self.polynomial(i, raw=True)
            require(len(q) == 2 and all(len(m) == 1 for m in q) and sum(q.values()) % P == 0, "invalid alias")
            a,b = sorted((root(m[0]) for m in q), key=priorities.__getitem__)
            self.rep[b] = a
        self.rep = [root(w) for w in range(count)]

    def polynomial(self, i, raw=False):
        require(type(i) is int and 0 <= i < len(self.rows), "invalid evidence row")
        a,b,c = self.rows[i]
        q = Counter()
        for x,u in a.items():
            for y,v in b.items():
                m = tuple(sorted((w if raw else self.rep[w]) for w in (x,y) if w))
                q[m] += u*v
        for w,v in c.items():
            q[((w if raw else self.rep[w]),) if w else ()] -= v
        return {m:k % P for m,k in q.items() if k % P}

    def equation(self, row, expected):
        q = self.polynomial(row)
        require(bool(q) and set(q) == set(expected), "different row support")
        pivot = next(iter(q))
        require(all((q[m]*expected[pivot] - expected[m]*q[pivot]) % P == 0 for m in q), "different row coefficients")

    def wire(self, w):
        require(type(w) is int and 0 < w < len(self.rep) and self.rep[w] == w, "invalid representative wire")
        return w

    def pack(self, desc, width=None):
        w = self.wire(desc["wire"])
        bs = [self.wire(b) for b in desc["digits"]]
        bool_rows = desc["boolean_rows"]
        require(len(bs) == len(bool_rows) and 0 < len(bs) <= 254 and
                (width is None or len(bs) == width) and len(set(bs)) == len(bs) and w not in bs, "invalid pack shape")
        for b,r in zip(bs,bool_rows):
            self.equation(r, {(b,b):1, (b,):-1})
        self.equation(desc["row"], {(w,):-1, **{(b,):1 << j for j,b in enumerate(bs)}})
        return w,bs


def verify(raw, known, target, certificate):
    """Replay the certificate. The caller supplies only independently shared wires."""
    raw = Path(raw)
    require(hashlib.sha256(raw.read_bytes()).hexdigest() == certificate["raw_sha256"], "different raw circuit")
    header, rows = read_r1cs(raw)
    checker = CheckedRows(header,rows,certificate["aliases"])
    require(type(target) is int and 0 < target < header[0], "invalid target")
    require(all(type(w) is int and 0 <= w < header[0] for w in known), "invalid shared wire")
    shared = {checker.rep[w] for w in checker.inputs | set(known)}
    source, bits = checker.pack(certificate["source"],254)
    require(source in shared, "packed source must be shared")
    acc, small = checker.pack(certificate["comparison"],135)
    checker.equation(certificate["zero_row"], {(small[127],):1})

    parts = certificate["parts"]
    require(len(parts) == 127, "missing comparator tiles")
    tiles = []
    for j,part in enumerate(parts):
        lo,hi = bits[2*j:2*j+2]
        w = checker.wire(part["wire"])
        q = checker.polynomial(part["row"])
        coeff = q.pop((w,),0)
        require(w not in (lo,hi) and coeff and all(set(m) <= {lo,hi} for m in q), "invalid comparator tile")
        # Exhaust the four Boolean inputs against the corresponding radix-4
        # digit of p-1. Checking all entries permits equivalent R1CS encodings.
        limit = ((P - 1) >> (2*j)) & 3
        for value in range(4):
            one = {b for b,on in ((lo,value & 1),(hi,value & 2)) if on}
            evaluated = sum(c for m,c in q.items() if set(m) <= one)
            expected = 1 << j if value < limit else (1 << 128) - (1 << j) if value > limit else 0
            require((coeff*expected + evaluated) % P == 0, "incorrect comparator truth table")
        tiles.append(w)
    require(len(set(tiles)) == len(tiles) and acc not in tiles, "invalid comparator tile sum")
    checker.equation(certificate["sum_row"], {(acc,):-1, **{(w,):1 for w in tiles}})
    require(127*(1 << 128) < (1 << 135) < P and P.bit_length() == 254, "unsupported field")
    # The integer sum cannot wrap. Modulo 2^128 its signed remainder is
    # sum_j s_j 2^j, with s_j equal to +1 for a smaller digit and -1 for a
    # greater digit. Its magnitude is below 2^127. The highest differing
    # digit controls the sign. Bit 127 zero excludes precisely a negative
    # remainder, hence the packed integer is <= p-1 and its digits are unique.
    established = {source,*bits}
    for proj in certificate["projections"]:
        w, digits = checker.pack(proj)
        require(set(digits) <= set(bits), "projection uses unrelated digits")
        established.add(w)
    require(checker.rep[target] in established, "target not covered by strict decomposition")
    return {w for w,r in enumerate(checker.rep) if r in established}


def prove(raw, known, target):
    raw = Path(raw)
    header,rows = read(raw)
    require(type(target) is int and 0 < target < header["wires"], "invalid target")
    require(all(type(w) is int and 0 <= w < header["wires"] for w in known), "invalid shared wire")
    view = EquationView(header,rows)
    digest = hashlib.sha256(raw.read_bytes()).hexdigest()
    for cert in candidates(view,known,target):
        cert["raw_sha256"] = digest
        try:
            established = verify(raw,known,target,cert)
        except ValueError:
            continue
        return dict(rule="strict_radix4_pack", proved_wires=sorted(established), certificate=cert)
    return dict(rule="strict_radix4_pack", proved_wires=[], certificate=None)
