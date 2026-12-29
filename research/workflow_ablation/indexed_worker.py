"""Positive-only recovery worker for cases that exceed native initialization budgets."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time
from functools import lru_cache

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "resource_guard"))
from bounded_run import require_containment
from indexed_r1cs import IndexedR1CS
from slice_proof import P, check, digest, render


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def fingerprint(path):
    s = path.stat()
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def hash_file(path):
    h = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(2**20), b""):
            h.update(block)
    return h.hexdigest()


def equation(row):
    if sum(len(lc) for lc in row) > 30:
        return "Read the original row coefficients with the rows tool."
    def expression(lc):
        terms = []
        for wire, value in lc.items():
            c = value if value < P // 2 + 1 else value - P
            name = f"w{wire}" if wire else ""
            term = name if name and abs(c) == 1 else (f"{abs(c)}*{name}" if name else str(abs(c)))
            if c < 0:
                terms.append("-" + term)
            else:
                terms.append(("+" if terms else "") + term)
        return "".join(terms) or "0"
    a, b, c = map(expression, row)
    return f"({a})*({b}) = {c}"


class IndexedWorker:
    def __init__(self, case, raw, circuit, raw_sha256, original_stat):
        self.case, self.raw, self.circuit = case, raw, circuit
        self.sha, self.original_stat = raw_sha256, original_stat
        self.check_identity()
        n, nout, npub, npriv = circuit.header
        self.inputs = range(1+nout, 1+nout+npub+npriv)
        self.outputs = list(range(1, nout+1))
        if not self.outputs:
            raise ValueError("positive-output workflow requires declared outputs")
        self.header = dict(prime=str(P), wires=n, rows=circuit.nrows,
                           inputs=list(self.inputs), outputs=self.outputs)
        self.verified = set()
        self.proofs = case / "slice-proofs"
        self.proofs.mkdir(exist_ok=True)
        self.history = case / "indexed-replay.json"
        self.ledger = []
        if self.history.is_file():
            record = json.loads(self.history.read_bytes())
            if record["raw_sha256"] != self.sha:
                raise ValueError("prior positive receipts belong to another input")
            for entry in record["proofs"]:
                target, ids = self.validate_slice(entry["target"], entry["rows"])
                if self.shared(target):
                    raise ValueError("duplicate or unnecessary fact in proof chain")
                binding, attempts, _, _, _ = self.solve(target, ids)
                if binding != entry or [a["status"] for a in attempts] != ["unsat", "unsat"]:
                    raise ValueError("previous slice failed replay")
                self.verified.add(target)
                self.ledger.append(entry)

    def check_identity(self):
        if fingerprint(self.raw) != self.original_stat:
            raise ValueError("original file changed since indexing")

    def wire(self, wire):
        if type(wire) is not int or not 0 < wire < self.circuit.header[0]:
            raise ValueError("invalid wire")
        return wire

    def ids(self, ids):
        if not isinstance(ids, list) or any(type(i) is not int or not 0 <= i < self.circuit.nrows for i in ids):
            raise ValueError("invalid original row IDs")
        return ids

    def shared(self, wire):
        return wire == 0 or wire in self.inputs or wire in self.verified

    def validate_slice(self, target, ids):
        target, ids = self.wire(target), self.ids(ids)
        if not ids:
            raise ValueError("select at least one original row")
        return target, sorted(set(ids))

    @lru_cache(maxsize=128)
    def incident(self, wire, limit):
        return self.circuit.incident([wire], limit=limit)[wire]

    def context(self, target, ids):
        rows = [(i, self.circuit.read(i)) for i in ids[:4]]
        wires = {w for _, row in rows for lc in row for w in lc if w and self.shared(w)}
        return dict(target=f"w{target}", equations=[dict(row=i, rows=str(i), equation=equation(r)) for i,r in rows],
                    shared_boundary=[dict(wire=f"w{w}", meaning="shared declared input" if w in self.inputs
                                          else "shared by replayed positive proof") for w in sorted(wires)[:6]],
                    obligation=f"Which original rows force w{target} equal across executions with shared inputs?",
                    suggested_actions=[dict(tool="try_slice", arguments=dict(target=target, rows=ids[:32]))] if ids else [])

    def state(self):
        remaining = [w for w in self.outputs if w not in self.verified]
        state = dict(raw_sha256=self.sha, header=self.header, status="NEEDS_ACTION" if remaining else "UNIQUE",
                     revision=len(self.verified), known_count=len(self.inputs)+1+len(self.verified),
                     open_outputs=remaining, known_count_is_lower_bound=True)
        if remaining:
            focus = remaining[0]
            state["proof_context"] = self.context(focus, self.incident(focus,32)["rows"])
        else:
            state["unique_proof_source"] = "indexed_original_row_dual_unsat"
        return state

    def solve(self, target, ids):
        self.check_identity()
        records = {i:self.circuit.read(i) for i in ids}
        wires = {target} | {w for row in records.values() for lc in row for w in lc if w}
        shared = {w for w in wires if self.shared(w)}
        query = render(records, ids, target, wires, shared)
        binding = dict(raw_sha256=self.sha, target=target, rows=ids, shared=sorted(shared), query_sha256=digest(query))
        stem = digest(json.dumps(binding, sort_keys=True).encode())
        path = self.proofs / (stem + ".smt2")
        save(path, query)
        solver = shutil.which("cvc5")
        if not solver:
            raise RuntimeError("cvc5 executable unavailable")
        attempts = [check(solver, "gb", path)]
        if attempts[0]["status"] == "unsat":
            if hash_file(path) != binding["query_sha256"] or hash_file(self.raw) != self.sha:
                raise ValueError("query or raw file changed before replay")
            attempts.append(check(solver, "split", path))
            if hash_file(path) != binding["query_sha256"]:
                raise ValueError("query changed during replay")
        self.check_identity()
        return binding, attempts, path, wires, shared

    def try_slice(self, args):
        if set(args) != {"target", "rows"}:
            raise ValueError("only target and original row IDs are supported")
        target, ids = self.validate_slice(args["target"], args["rows"])
        if self.shared(target):
            return dict(outcome="ALREADY_PROVED", target=target, state=self.state())
        binding, attempts, query, wires, shared = self.solve(target, ids)
        accepted = [a["status"] for a in attempts] == ["unsat","unsat"]
        receipt = query.with_suffix(".json")
        save(receipt, json.dumps(dict(**binding, attempts=attempts, accepted=accepted)).encode())
        omitted = []
        if accepted:
            ledger = self.ledger + [binding]
            save(self.history, json.dumps(dict(raw_sha256=self.sha,proofs=ledger)).encode())
            self.verified.add(target)
            self.ledger = ledger
        else:
            frontier = sorted(wires,key=lambda w:(w != target, w in shared, w))[:12]
            seen = set(ids)
            adjacent = self.circuit.incident(frontier, limit=16+len(ids))
            for wire in frontier:
                for i in adjacent[wire]["rows"]:
                    if i not in seen:
                        seen.add(i)
                        omitted.append(i)
                    if len(omitted) == 16:
                        break
                if len(omitted) == 16:
                    break
        return dict(outcome="ACCEPTED" if accepted else "OPEN", solver_status=attempts[0]["status"],
                    replay_status=attempts[1]["status"] if len(attempts)==2 else None,
                    target=target, selected_count=len(ids), omitted_incident_rows=omitted,
                    receipt=str(receipt), state=self.state())

    def read_rows(self, ids):
        result = []
        for i in self.ids(ids):
            a,b,c = self.circuit.read(i)
            result.append(dict(id=i,A=a,B=b,C=c))
        return result

    def execute(self, name, args):
        self.check_identity()
        if name == "advance":
            return dict(state=self.state())
        if name == "status":
            targets = [self.wire(w) for w in args.get("targets", [])]
            return dict(**self.state(), target_status={w:"PROVED" if self.shared(w) else "OPEN" for w in targets})
        if name == "rows":
            return dict(rows=self.read_rows(args["ids"]))
        if name == "inspect":
            w = self.wire(args["target"])
            offset, limit = args.get("offset",0), args.get("limit",8)
            if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
                raise ValueError("invalid row page")
            matches = self.incident(w,min(self.circuit.nrows,offset+limit))
            ids = matches["rows"][offset:offset+limit]
            return dict(target=w,target_known=self.shared(w),total=matches["total"],rows=self.read_rows(ids),
                        proof_context=self.context(w, ids))
        if name == "try_slice":
            return self.try_slice(args)
        if name == "finish_open":
            return dict(outcome="OPEN", state=self.state())
        raise ValueError("unsupported proof action in indexed recovery")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--raw", type=Path, required=True)
    args = parser.parse_args()
    require_containment()
    case, raw = args.case.resolve(), args.raw.resolve()
    identity = json.loads((case.parent / "run.json").read_bytes())
    original_stat = fingerprint(raw)
    if identity["case"] != raw.stem or hash_file(raw) != identity["raw_sha256"]:
        raise ValueError("raw file does not match controller manifest")
    with IndexedR1CS(raw, watch=(1,), limit=32) as circuit:
        worker = IndexedWorker(case,raw,circuit,identity["raw_sha256"],original_stat)
        for line in sys.stdin:
            rid = None
            start = time.monotonic()
            try:
                request = json.loads(line)
                rid = request["id"]
                value = worker.execute(request["name"],request["arguments"])
                response = dict(ok=True,value=value)
            except Exception as exc:
                response = dict(ok=False,error=type(exc).__name__,message=str(exc))
            print(json.dumps(dict(response,id=rid,wall_seconds=time.monotonic()-start)),flush=True)


if __name__ == "__main__":
    main()
