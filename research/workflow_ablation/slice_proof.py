"""Positive two-copy proofs over authenticated original BN254 constraint rows."""
import hashlib
import json
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "counterexample_checker"))
from independent_r1cs import P, read_r1cs


def digest(data):
    return hashlib.sha256(data).hexdigest()


def form(lc, side, shared):
    terms = []
    for wire, factor in sorted(lc.items()):
        constant = f"#f{factor}m{P}"
        if wire == 0:
            terms.append(constant)
            continue
        symbol = f"s{wire}" if wire in shared else f"{side}{wire}"
        terms.append(symbol if factor == 1 else f"(ff.mul {constant} {symbol})")
    if len(terms) < 2:
        return terms[0] if terms else f"#f0m{P}"
    return "(ff.add " + " ".join(terms) + ")"


def render(rows, selected, target, wires, shared):
    lines = ["(set-logic QF_FF)", f"(define-sort F () (_ FiniteField {P}))"]
    for wire in sorted(wires):
        prefixes = ("s",) if wire in shared else ("a", "b")
        for prefix in prefixes:
            lines.append(f"(declare-const {prefix}{wire} F)")
    for index in selected:
        for side in ("a", "b"):
            a, b, c = (form(lc, side, shared) for lc in rows[index])
            lines.append(f"(assert (= (ff.mul {a} {b}) {c}))")
    lines.extend([f"(assert (distinct a{target} b{target}))", "(check-sat)"])
    return ("\n".join(lines) + "\n").encode("ascii")


def check(solver, backend, path):
    start = time.monotonic()
    try:
        proc = subprocess.run([solver, f"--ff-solver={backend}", "--tlimit=4000", str(path)],
                              capture_output=True, text=True, timeout=6)
        answer = proc.stdout.strip()
        status = answer if proc.returncode == 0 and answer in {"sat","unsat","unknown"} else "error"
        if "timeout" in (proc.stderr + answer).lower():
            status = "timeout"
        detail = proc.stderr.strip()[:500]
    except subprocess.TimeoutExpired:
        status, detail = "timeout", ""
    return dict(backend=backend, status=status, elapsed=round(time.monotonic()-start, 3), detail=detail)


class PositiveSlice:
    slice_known = frozenset()

    def known(self, snapshot):
        return super().known(snapshot) | self.slice_known

    def execute(self, name, arguments, rid):
        if name != "try_slice":
            return super().execute(name, arguments, rid)
        if not isinstance(arguments, dict) or set(arguments) != {"target","rows"}:
            raise ValueError("try_slice takes only target and original row IDs")
        target, ids = arguments["target"], arguments["rows"]
        identity = self.k.identity()
        raw = Path(identity["raw"])
        raw_digest = identity["raw_sha256"]
        if digest(raw.read_bytes()) != raw_digest:
            raise ValueError("original circuit digest changed")
        if getattr(self, "_slice_digest", None) != raw_digest:
            if self.slice_known:
                raise ValueError("circuit identity changed after slice proof")
            self._slice_header, self._slice_rows = read_r1cs(raw)
            self._slice_support = [set().union(*row) - {0} for row in self._slice_rows]
            self._slice_incidence = defaultdict(list)
            for index, support in enumerate(self._slice_support):
                for wire in support:
                    self._slice_incidence[wire].append(index)
            self._slice_digest = raw_digest
        nw, outputs, public, private = self._slice_header
        if type(target) is not int or not 0 < target < nw:
            raise ValueError("invalid target wire")
        if not isinstance(ids, list) or not ids or any(type(i) is not int or not 0 <= i < len(self._slice_rows) for i in ids):
            raise ValueError("invalid original row IDs")
        selected = sorted(set(ids))
        snapshot = self.k.snapshot()
        known = set(self.known(snapshot)) | set(range(1+outputs, 1+outputs+public+private))
        if target in known:
            return dict(outcome="ALREADY_PROVED", target=target, state=self.compact())
        wires = {target}.union(*(self._slice_support[i] for i in selected))
        shared = wires & known
        query = render(self._slice_rows, selected, target, wires, shared)
        query_digest = digest(query)
        binding = dict(raw_sha256=raw_digest, target=target, rows=selected,
                       shared=sorted(shared), query_sha256=query_digest)
        stem = digest(json.dumps(binding, sort_keys=True).encode())
        folder = self.case / "slice-proofs"
        folder.mkdir(exist_ok=True)
        path = folder / (stem + ".smt2")
        path.write_bytes(query)
        solver = shutil.which("cvc5")
        if not solver:
            raise RuntimeError("cvc5 executable unavailable")
        attempts = [check(solver, "gb", path)]
        if attempts[0]["status"] == "unsat":
            if digest(path.read_bytes()) != query_digest:
                raise ValueError("replay query digest changed")
            attempts.append(check(solver, "split", path))
        accepted = [a["status"] for a in attempts] == ["unsat", "unsat"]
        receipt_path = folder / (stem + ".json")
        details = dict(**binding, attempts=attempts, accepted=accepted)
        receipt_path.write_text(json.dumps(details))
        if accepted:
            self.slice_known = self.slice_known | {target}
            self.refresh_feedback(self.k.snapshot())
        selected_set = set(selected)
        open_wires = wires - shared
        # Include shared-input incidences as well. An omitted relation can
        # exclude a local input even when its only overlap is a shared wire.
        frontier = sorted(wires, key=lambda w: (w != target, w not in open_wires, len(self._slice_incidence[w]), w))
        suggestions = []
        seen = set(selected_set)
        for w in frontier:
            for i in self._slice_incidence[w]:
                if i not in seen:
                    seen.add(i)
                    suggestions.append(i)
                if len(suggestions) == 16:
                    break
            if len(suggestions) == 16:
                break
        return dict(outcome="ACCEPTED" if accepted else "OPEN", target=target,
                    solver_status=attempts[0]["status"], replay_status=attempts[-1]["status"] if len(attempts)==2 else None,
                    selected_count=len(selected), omitted_incident_rows=[] if accepted else suggestions,
                    receipt=str(receipt_path), state=self.compact())
