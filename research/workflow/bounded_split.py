"""Original-row certificates for injective bounded finite-field decompositions."""
import hashlib
import sys
from collections import Counter, defaultdict, deque
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "counterexample_checker"))
from canonical_r1cs import P, read
from independent_r1cs import read_r1cs


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Substitution:
    """Only exact wire equalities and exact scalar values justified by rows."""
    def __init__(self, n):
        self.roots = list(range(n))
        self.constants = {}

    def root(self, w):
        while self.roots[w] != w:
            self.roots[w] = self.roots[self.roots[w]]
            w = self.roots[w]
        return w

    def form(self, side):
        values = Counter()
        for wire, coefficient in side.items():
            if wire == 0:
                values[0] += coefficient
                continue
            w = self.root(wire)
            if w in self.constants:
                values[0] += coefficient * self.constants[w]
            else:
                values[w] += coefficient
        return {w: v % P for w, v in values.items() if v % P}

    def polynomial(self, row):
        a, b, c = map(self.form, row)
        terms = Counter()
        for x, u in a.items():
            for y, v in b.items():
                terms[tuple(sorted(w for w in (x, y) if w))] += u * v
        for w, v in c.items():
            terms[(w,) if w else ()] -= v
        return {m: v % P for m, v in terms.items() if v % P}

    def reduce(self, row):
        q = self.polynomial(row)
        if not q or any(len(m) > 1 for m in q):
            return False
        vars_ = [m[0] for m in q if m]
        if len(vars_) == 1:
            w, = vars_
            self.constants[w] = -q.get((), 0) * pow(q[(w,)], -1, P) % P
            return True
        if len(vars_) == 2 and () not in q and sum(q.values()) % P == 0:
            first, second = sorted(vars_)
            self.roots[second] = first
            return True
        return False


def boolean_wire(q):
    if len(q) == 2 and sum(q.values()) % P == 0:
        term, square = sorted(q, key=len)
        if len(term) == 1 and square == term + term:
            return term[0]
    return None


def packed_bound(q, wire, boolean_rows):
    if (wire,) not in q or len(q) < 2 or any(len(m) != 1 for m in q):
        return None
    scale = -pow(q[(wire,)], -1, P)
    if any(m[0] not in boolean_rows for m in q if m != (wire,)):
        return None
    # Each summand is an integer weight times a checked zero-or-one digit.
    maximum = sum((scale * c) % P for m, c in q.items() if m != (wire,))
    return maximum if maximum < P else None


def injective(weights, bounds):
    # For the highest differing digit, its nonzero term dominates every lower
    # difference. The bound on the total difference rules out a nonzero multiple of P.
    span = 0
    for coefficient, w in sorted(weights):
        if coefficient <= span:
            return False
        span += coefficient * bounds[w]
        if span >= P:
            return False
    return True


def weights(q, scale):
    result = []
    for (wire,), coefficient in q.items():
        v = coefficient * scale % P
        result.append((min(v, P-v), wire))
    return result


def initial(h, known, target):
    n, outputs, public, private = h
    require(type(target) is int and 0 < target < n, "invalid target")
    require(all(type(w) is int and 0 <= w < n for w in known), "invalid proved premise")
    return {0, *known, *range(1 + outputs, 1 + outputs + public + private)}


def prove(raw, known, target):
    """Generate replayable facts within the target's still-open component."""
    header, rows = read(raw)
    n = header["wires"]
    seed = initial((n,len(header["outputs"]),len(header["inputs"]),0), known, target)
    empty = {"proved_wires": [], "certificate": None}
    if target in seed:
        return empty
    env = Substitution(n)
    usable = [i for i, (a,b,c) in enumerate(rows) if len(a)*len(b) <= 512]
    reductions = []
    # Short rows can become aliases only after earlier constant substitutions.
    simple = [i for i in usable if sum(map(len, rows[i])) <= 10]
    while True:
        new = [i for i in simple if env.reduce(rows[i])]
        if not new:
            break
        reductions.extend(new)
    shared = {env.root(w) for w in seed} | set(env.constants)
    if env.root(target) in shared:
        return empty
    polys = {i: env.polynomial(rows[i]) for i in usable}
    bits = {}
    bounds, sources = {}, {}
    neighbors = defaultdict(set)
    for i, q in polys.items():
        bit = boolean_wire(q)
        if bit is not None:
            bits.setdefault(bit, i)
        open_wires = {w for m in q for w in m} - shared
        if len(open_wires) > 1:
            anchor = min(open_wires)
            neighbors[anchor].update(open_wires)
            for w in open_wires:
                neighbors[w].add(anchor)
    pending = deque([env.root(target)])
    reachable = set(pending)
    while pending:
        fresh = neighbors[pending.popleft()] - reachable
        reachable.update(fresh)
        pending.extend(fresh)
    for w, i in bits.items():
        bounds[w], sources[w] = 1, ("bool", i)
    for i, q in polys.items():
        if any(len(m) != 1 for m in q):
            continue
        candidates = [w for w, in q if w not in bits]
        if len(candidates) != 1:
            continue
        w, = candidates
        maximum = packed_bound(q, w, bits)
        if maximum is not None and maximum < bounds.get(w, P):
            bounds[w], sources[w] = maximum, ("pack", i)
    steps, cited_bits, cited_bounds = [], {}, {}
    while True:
        count = len(steps)
        for i, q in polys.items():
            residual = {m:c for m,c in q.items() if any(w not in shared for w in m)}
            if len(residual) < 2 or any(len(m) != 1 or m[0] not in bounds or m[0] not in reachable for m in residual):
                continue
            for mon in sorted(residual, key=lambda term:min(residual[term],P-residual[term]))[:4]:
                scale = pow(residual[mon], -1, P)
                if not injective(weights(residual, scale), bounds):
                    continue
                digits = sorted(w for w, in residual)
                for w in digits:
                    kind, row_id = sources[w]
                    cited_bounds[str(w)] = [kind, row_id]
                    if kind == "pack":
                        for (bit,) in polys[row_id]:
                            if bit != w:
                                cited_bits[str(bit)] = bits[bit]
                steps.append({"row": i, "scale": scale, "wires": digits})
                shared.update(digits)
                break
        if len(steps) == count:
            break
    if not steps:
        return empty
    cert = dict(version=1, raw_sha256=hashlib.sha256(Path(raw).read_bytes()).hexdigest(),
                target=target, reductions=reductions, boolean_rows=cited_bits, bounds=cited_bounds, steps=steps)
    return {"proved_wires": sorted(verify(raw, known, target, cert)), "certificate": cert}


def verify(raw, known, target, certificate):
    """Replay every mathematical premise on the independent R1CS parser."""
    cert = certificate
    require(cert["version"] == 1 and cert["target"] == target, "certificate type or target changed")
    require(hashlib.sha256(Path(raw).read_bytes()).hexdigest() == cert["raw_sha256"], "raw digest changed")
    header, rows = read_r1cs(raw)
    seed = initial(header, known, target)
    env = Substitution(header[0])

    def row(i):
        require(type(i) is int and 0 <= i < len(rows), "invalid raw row")
        return rows[i]

    for i in cert["reductions"]:
        require(env.reduce(row(i)), "row fails exact constant/alias reduction")
    shared = {env.root(w) for w in seed} | set(env.constants)
    bits, bounds = {}, {}
    for key, i in cert["boolean_rows"].items():
        w = int(key)
        require(boolean_wire(env.polynomial(row(i))) == w, "missing Boolean premise for packed digit")
        bits[w] = i
    for key, (kind, i) in cert["bounds"].items():
        w = int(key)
        q = env.polynomial(row(i))
        if kind == "bool":
            require(boolean_wire(q) == w, "missing Boolean split limb")
            bounds[w] = 1
        else:
            require(kind == "pack", "invalid bound proof")
            maximum = packed_bound(q, w, bits)
            require(maximum is not None, "invalid packed bound or possible field wrap")
            bounds[w] = maximum
    gained = set()
    for step in cert["steps"]:
        q = env.polynomial(row(step["row"]))
        residual = {m:c for m,c in q.items() if any(w not in shared for w in m)}
        require(len(residual) >= 2 and all(len(m) == 1 and m[0] in bounds for m in residual),
                "split includes an unverified term or limb")
        digits = sorted(w for w, in residual)
        require(step["wires"] == digits, "incorrect split digits")
        scale = step["scale"]
        require(type(scale) is int and 0 < scale < P and injective(weights(residual,scale), bounds),
                "split lacks integer dominance or could wrap modulo the field")
        gained.update(digits)
        shared.update(digits)
    return {w for w in range(1,header[0]) if w not in seed and env.root(w) in gained}
