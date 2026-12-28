"""Fixed-rule counterexample construction for the independent NONUNIQUE lane.

Two sources of a candidate pair, neither of which trusts a solver verdict:

* ``assignments_from_model`` parses a cvc5 finite-field model produced by a
  separate model-enabled query.  The model is only a candidate; the legacy
  two-parser checker remains the authority.
* ``fuzz_pair`` is a deterministic local search over the original rows.  It is
  seeded by the declared inputs and the optional slice hints, mutates declared
  outputs, and repairs the remaining wires.  It never calls a model API.

No historical labels, old counterexamples or prompt explanations are read.
"""
import hashlib
import math
import random
import re
import struct
import time
from pathlib import Path

P = 21888242871839275222246405745257275088548364400416034343698204186575808495617
PREFIX = struct.Struct("<4sII")
SECTION = struct.Struct("<IQ")
HEADER = struct.Struct("<I32sIIIIQI")

_DEFINE = re.compile(
    r"\(define-fun\s+([a-z]\d+)\s+\(\)\s+(?:F|\(_\s+FiniteField\s+\d+\))\s+([^()\s]+)\s*\)")
_FF = re.compile(r"#f(\d+)m(\d+)")
_INT = re.compile(r"-?\d+")


def read_header(path):
    """Return (wires, outputs, public, private, rows) without scanning rows."""
    with Path(path).open("rb") as stream:
        prefix = stream.read(PREFIX.size)
        if len(prefix) != PREFIX.size:
            raise ValueError("truncated R1CS prefix")
        magic, version, count = PREFIX.unpack(prefix)
        if (magic, version) != (b"r1cs", 1):
            raise ValueError("unsupported R1CS prefix")
        sections = {}
        for _ in range(count):
            raw = stream.read(SECTION.size)
            kind, length = SECTION.unpack(raw)
            sections[kind] = (stream.tell(), length)
            stream.seek(length, 1)
        if 1 not in sections or sections[1][1] != HEADER.size:
            raise ValueError("unexpected R1CS header")
        stream.seek(sections[1][0])
        size, field, wires, outs, public, private, _, rows = HEADER.unpack(
            stream.read(HEADER.size))
        if size != 32 or int.from_bytes(field, "little") != P:
            raise ValueError("unsupported finite field")
        return wires, outs, public, private, rows


def shared_wires(header):
    wires, outs, public, private, _ = header
    return set(range(1 + outs, 1 + outs + public + private))


def _model_value(text):
    match = _FF.fullmatch(text)
    if match:
        if int(match.group(2)) != P:
            raise ValueError("model uses a different finite field")
        return int(match.group(1)) % P
    if text.startswith("(-") and text.endswith(")"):
        return (-int(text[2:-1])) % P
    if _INT.fullmatch(text):
        return int(text) % P
    raise ValueError("unsupported model value")


def assignments_from_model(text, header):
    """Build the two full assignments named in a cvc5 model, or return None."""
    wires, outs, public, private, _ = header
    values = {}
    for name, value in _DEFINE.findall(text):
        values[name] = _model_value(value)
    if not values:
        return None
    shared = shared_wires(header)
    pair = []
    for side in ("a", "b"):
        vector = [0] * wires
        vector[0] = 1
        for wire in range(1, wires):
            name = f"s{wire}" if wire in shared else f"{side}{wire}"
            vector[wire] = values.get(name, 0)
        pair.append(vector)
    return pair


def _eval(form, assignment):
    return sum(coef * assignment[wire] for wire, coef in form.items()) % P


def residual(row, assignment):
    a, b, c = row
    return (_eval(a, assignment) * _eval(b, assignment) - _eval(c, assignment)) % P


def _solve(row, assignment, wire):
    """Solve one row for ``wire`` when the equation is linear in that wire."""
    a, b, c = row
    a_has, b_has, c_has = wire in a, wire in b, wire in c
    if sum((a_has, b_has, c_has)) != 1:
        return None

    def split(form):
        slope = form.get(wire, 0)
        base = sum(coef * assignment[w] for w, coef in form.items() if w != wire) % P
        return slope % P, base

    ka, da = split(a)
    kb, db = split(b)
    kc, dc = split(c)
    if kc:
        # (ka*x+da)*(kb*x+db) = kc*x+dc; only linear when one factor is constant.
        if ka and kb:
            return None
        denominator = (ka * db + kb * da - kc) % P
        return ((dc - da * db) * pow(denominator, -1, P)) % P if denominator else None
    if ka:
        # (ka*x+da)*db = dc
        denominator = (ka * db) % P
        return ((dc - da * db) * pow(denominator, -1, P)) % P if denominator else None
    if kb:
        denominator = (kb * da) % P
        return ((dc - db * da) * pow(denominator, -1, P)) % P if denominator else None
    return None


def _support(row):
    return {wire for form in row for wire in form if wire}


def _violations(circuit, assignment, limit=None):
    bad = []
    for index in range(len(circuit)):
        try:
            row = circuit.read(index)
        except ValueError:
            raise
        if residual(row, assignment):
            bad.append(index)
            if limit is not None and len(bad) >= limit:
                break
    return bad


def _propagate(circuit, assignment, fixed, passes=2):
    for _ in range(passes):
        changed = False
        for index in range(len(circuit)):
            row = circuit.read(index)
            if not residual(row, assignment):
                continue
            for wire in sorted(_support(row)):
                if wire in fixed or wire == 0:
                    continue
                value = _solve(row, assignment, wire)
                if value is not None and value != assignment[wire]:
                    assignment[wire] = value
                    changed = True
                    break
        if not changed:
            break


def _repair(circuit, assignment, fixed, rng, deadline, sweeps):
    for _ in range(sweeps):
        if time.monotonic() >= deadline:
            return False
        bad = _violations(circuit, assignment)
        if not bad:
            return True
        rng.shuffle(bad)
        for index in bad[:64]:
            row = circuit.read(index)
            if not residual(row, assignment):
                continue
            choices = [w for w in sorted(_support(row)) if w not in fixed and w != 0]
            if not choices:
                continue
            wire = rng.choice(choices)
            value = _solve(row, assignment, wire)
            if value is None or rng.random() < 0.25:
                value = rng.randrange(0, 8)
            assignment[wire] = value % P
        if time.monotonic() >= deadline:
            return False
    return not _violations(circuit, assignment, limit=1)


def _candidate_pair(circuit, header, rng, deadline, sweeps, preferred_output=None,
                    restarts=3):
    wires, outs, public, private, _ = header
    inputs = shared_wires(header)
    outputs = list(range(1, 1 + outs))
    if preferred_output in outputs:
        outputs.remove(preferred_output)
        outputs.insert(0, preferred_output)
    best = None
    for _ in range(restarts):
        assignment = [0] * wires
        assignment[0] = 1
        _propagate(circuit, assignment, inputs, passes=1)
        if _violations(circuit, assignment, limit=1):
            if not _repair(circuit, assignment, inputs, rng, deadline, sweeps):
                continue
        if _violations(circuit, assignment, limit=1):
            continue
        if not outputs:
            continue
        for output in outputs:
            other = list(assignment)
            other[output] = rng.randrange(0, 8)
            if other[output] == assignment[output]:
                continue
            if _violations(circuit, other, limit=1):
                # Keep the forced output difference; repair only the other wires.
                if not _repair(circuit, other, inputs | {output}, rng, deadline, sweeps):
                    continue
            if _violations(circuit, other, limit=1):
                continue
            if any(other[i] != assignment[i] for i in outputs):
                best = (assignment, other)
                return best
    return best


def fuzz_pair(circuit, header, deadline, seed, max_rows=20000, sweeps=80,
              preferred_output=None):
    """Return a pair candidate or None.  Never trusts the pair as proof."""
    wires, outs, public, private, rows = header
    if rows > max_rows or wires == 0:
        return None
    rng = random.Random(seed)
    return _candidate_pair(circuit, header, rng, deadline, sweeps,
                           preferred_output=preferred_output)


def pair_valid(circuit, header, pair):
    """Cheap local predicate; the legacy checker remains the admission authority."""
    wires, outs, public, private, _ = header
    if not isinstance(pair, (list, tuple)) or len(pair) != 2:
        return False
    if any(not isinstance(vector, list) or len(vector) != wires or vector[0] != 1
           for vector in pair):
        return False
    shared = shared_wires(header)
    if any(pair[0][wire] != pair[1][wire] for wire in shared):
        return False
    if not any(pair[0][wire] != pair[1][wire] for wire in range(1, 1 + outs)):
        return False
    for vector in pair:
        for index in range(len(circuit)):
            if residual(circuit.read(index), vector):
                return False
    return True


def deterministic_seed(raw_sha256, case, trigger):
    return int.from_bytes(hashlib.sha256(
        f"{raw_sha256}:{case}:{trigger}".encode()).digest()[:8], "little")
