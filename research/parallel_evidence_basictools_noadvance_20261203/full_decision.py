"""Stream the entire two-copy R1CS decision query to cvc5 and record its verdict."""
import argparse
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from counterexample import assignments_from_model, read_header
from indexed_r1cs import IndexedR1CS, P
from slice_proof import form

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "process_guard_v2"))
from bounded_run import require_containment


class Expired(Exception):
    pass


class Cancelled(Exception):
    pass


def interrupt(signum, frame):
    if signum == signal.SIGALRM:
        raise Expired
    raise Cancelled


def stream_digest(raw):
    digest = hashlib.sha256()
    raw.seek(0)
    for chunk in iter(lambda: raw.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def write_query(circuit, entry, pipe, record, models=False, single_output=None):
    wires, outputs, public, private = circuit.header
    shared = range(1 + outputs, 1 + outputs + public + private)
    hints = entry["rows"]
    if not isinstance(hints, list) or any(type(i) is not int or not 0 <= i < len(circuit) for i in hints):
        raise ValueError("invalid priority row IDs")
    target = entry["target"]
    if target is not None and (type(target) is not int or not 0 < target < wires):
        raise ValueError("invalid target hint")
    priority = dict.fromkeys(hints)
    coverage = record["coverage"]
    coverage.update(original_rows=len(circuit), declared_outputs=outputs, shared_inputs=len(shared))
    record["hints"] = dict(target=target, priority_rows=len(priority),
                           target_is_declared_output=(target is not None and 1 <= target <= outputs),
                           effect="ordering hints only; all rows and all declared outputs are always encoded")
    digest = hashlib.sha256()

    def emit(fragment):
        data = fragment.encode("ascii")
        pipe.write(data)
        digest.update(data)

    emit("(set-logic QF_FF)\n")
    emit("(set-option :produce-models true)\n" if models else "(set-option :produce-models false)\n")
    emit(f"(define-sort F () (_ FiniteField {P}))\n")
    # Constant wire zero is represented by the constant term in each form.
    # Unreferenced auxiliary wires are freely extendible in both copies.
    declared = bytearray(wires)
    declared[0] = 1

    def declare(wire):
        if not declared[wire]:
            prefixes = ("s",) if wire in shared else ("a", "b")
            for prefix in prefixes:
                emit(f"(declare-const {prefix}{wire} F)\n")
            declared[wire] = 1

    for wire in range(1, 1 + outputs + len(shared)):
        declare(wire)
    for i in itertools.chain(priority, (i for i in range(len(circuit)) if i not in priority)):
        row = circuit.read(i)
        for lc in row:
            for wire in lc:
                declare(wire)
        for side in ("a", "b"):
            a, b, c = (form(lc, side, shared) for lc in row)
            emit(f"(assert (= (ff.mul {a} {b}) {c}))\n")
        coverage["encoded_rows"] += 1
    output_ids = range(1, 1 + outputs)
    if single_output is not None:
        if type(single_output) is not int or not 1 <= single_output <= outputs:
            raise ValueError("invalid single output")
        emit(f"(assert (distinct a{single_output} b{single_output}))\n")
    elif outputs == 0:
        emit("(assert false)\n")
    elif outputs == 1:
        emit("(assert (distinct a1 b1))\n")
    else:
        emit("(assert (or")
        if target in output_ids:
            emit(f" (distinct a{target} b{target})")
        for wire in output_ids:
            if wire != target:
                emit(f" (distinct a{wire} b{wire})")
        emit("))\n")
    emit("(check-sat)\n")
    if models:
        emit("(get-model)\n")
    pipe.flush()
    coverage["complete"] = True
    record["query_sha256"] = digest.hexdigest()


def run_query(raw_path, entry, deadline, record, models=False, extra_seconds=None,
              single_output=None):
    exe = shutil.which("cvc5")
    if not exe:
        raise FileNotFoundError("cvc5 is unavailable")
    with raw_path.open("rb") as raw:
        initial_ctime = os.fstat(raw.fileno()).st_ctime_ns
        if stream_digest(raw) != entry["raw_sha256"]:
            raise ValueError("original R1CS digest mismatch")
        # A path replacement cannot redirect the index to a different inode.
        with IndexedR1CS(Path(f"/proc/self/fd/{raw.fileno()}")) as circuit:
            seconds = deadline - time.monotonic()
            if extra_seconds is not None:
                seconds = min(seconds, extra_seconds)
            if seconds <= 0:
                raise Expired
            argv = [exe, "--lang=smt2", "--ff-solver=gb", f"--tlimit={max(1, int(seconds * 1000))}"]
            with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
                proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=stdout, stderr=stderr)
                try:
                    try:
                        write_query(circuit, entry, proc.stdin, record, models=models,
                                    single_output=single_output)
                        proc.stdin.close()
                    except BrokenPipeError:
                        # Inspect solver diagnostics; an early exit cannot give a decision.
                        pass
                    code = proc.wait()
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
                    try:
                        proc.stdin.close()
                    except BrokenPipeError:
                        pass
                stdout.seek(0)
                stderr.seek(0)
                answer = ""
                for _ in range(4):
                    line = stdout.readline(1024).decode("ascii", errors="replace").strip()
                    if line:
                        answer = line
                        break
                body = stdout.read(64 * 1024 * 1024).decode("ascii", errors="replace")
                detail = stderr.read(2048).decode("utf-8", errors="replace")
        if code != 0 or not record["coverage"]["complete"] or answer not in {"sat", "unsat", "unknown"}:
            if "timeout" in (answer + detail).lower() or "time limit" in (answer + detail).lower():
                raise Expired
            raise RuntimeError(f"cvc5 returned no complete decision (exit {code}): {detail[:300]}")
        if stream_digest(raw) != entry["raw_sha256"] or os.fstat(raw.fileno()).st_ctime_ns != initial_ctime:
            raise ValueError("original R1CS changed while encoding")
        if time.monotonic() >= deadline:
            raise Expired
        return answer, body


def solve(raw_path, entry, deadline, record, reserve=0.0):
    remaining = deadline - time.monotonic()
    budget = max(1.0, remaining - reserve)
    answer, _ = run_query(raw_path, entry, deadline, record, models=False,
                          extra_seconds=budget)
    return answer


def model_attempt(raw_path, entry, deadline, header, seconds):
    """Ask a second, model-enabled query for one sat assignment pair.

    This is not a second opinion on the verdict; its output is only a candidate
    pair that the legacy two-parser checker must verify.
    """
    record = dict(case=entry["case"], raw_sha256=entry["raw_sha256"], trigger=entry["trigger"],
                  coverage=dict(original_rows=None, encoded_rows=0, declared_outputs=None,
                                shared_inputs=None, complete=False))
    if seconds <= 0 or time.monotonic() + 2 >= deadline:
        return dict(status="skipped", reason="no remaining time")
    timer = hasattr(signal, "setitimer")
    if timer:
        signal.setitimer(signal.ITIMER_REAL, max(1.0, seconds + 2))
    try:
        answer, body = run_query(raw_path, entry, deadline, record, models=True,
                                 extra_seconds=seconds)
    except Expired:
        return dict(status="timeout", reason="model query reached the deadline")
    except (OSError, ValueError, RuntimeError) as exc:
        return dict(status="error", reason=f"{type(exc).__name__}: {exc}")
    finally:
        if timer:
            signal.setitimer(signal.ITIMER_REAL, 0)
    if answer != "sat":
        return dict(status="unavailable", solver_status=answer,
                    reason="model query did not return sat")
    pair = assignments_from_model(body, header)
    if pair is None:
        return dict(status="unparsed", solver_status=answer,
                    reason="cvc5 output contained no complete finite-field model")
    return dict(status="candidate", solver_status=answer, assignments=pair,
                query_sha256=record.get("query_sha256"))


def targeted_attempt(raw_path, entry, deadline, header, preferred_output=None):
    """After unknown/timeout, isolate one declared output at a time.

    A sat model for a single output is a different query from the original
    disjunction and can be strictly easier.  Any candidate is still handed to
    the legacy checker through the evidence lane.
    """
    wires, outputs, public, private, _ = header
    if outputs <= 0:
        return dict(status="no_outputs")
    remaining = deadline - time.monotonic()
    if remaining <= 8:
        return dict(status="skipped", reason="no remaining time")
    order = list(range(1, 1 + outputs))
    if preferred_output in order:
        order.remove(preferred_output)
        order.insert(0, preferred_output)
    order = order[:4]
    budget = min(20.0, max(3.0, remaining * 0.4 / len(order)))
    attempts = []
    for output in order:
        if deadline - time.monotonic() <= 2:
            break
        record = dict(case=entry["case"], raw_sha256=entry["raw_sha256"],
                      trigger=entry["trigger"],
                      coverage=dict(original_rows=None, encoded_rows=0,
                                    declared_outputs=None, shared_inputs=None,
                                    complete=False))
        timer = hasattr(signal, "setitimer")
        if timer:
            signal.setitimer(signal.ITIMER_REAL, max(1.0, budget + 2))
        try:
            answer, body = run_query(raw_path, entry, deadline, record, models=True,
                                     extra_seconds=budget, single_output=output)
        except Expired:
            attempts.append(dict(output=output, status="timeout"))
            break
        except (OSError, ValueError, RuntimeError) as exc:
            attempts.append(dict(output=output, status="error",
                                 reason=f"{type(exc).__name__}: {exc}"))
            continue
        finally:
            if timer:
                signal.setitimer(signal.ITIMER_REAL, 0)
        if answer == "sat":
            pair = assignments_from_model(body, header)
            attempts.append(dict(output=output, status="candidate" if pair else "sat_unparsed"))
            if pair:
                return dict(status="candidate", output=output, assignments=pair,
                            attempts=attempts)
        else:
            attempts.append(dict(output=output, status=answer))
            if answer == "unsat":
                continue
            break
    status = "unsat" if attempts and all(a["status"] == "unsat" for a in attempts) else "no_candidate"
    return dict(status=status, attempts=attempts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--entry", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--deadline-monotonic", type=float, required=True)
    args = parser.parse_args()
    if not math.isfinite(args.deadline_monotonic):
        parser.error("expected a finite monotonic deadline")
    require_containment()
    record = dict(case=None, raw_sha256=None, query_sha256=None,
                  coverage=dict(original_rows=None, encoded_rows=0, declared_outputs=None,
                                shared_inputs=None, complete=False))
    try:
        signal.signal(signal.SIGTERM, interrupt)
        signal.signal(signal.SIGINT, interrupt)
        signal.signal(signal.SIGALRM, interrupt)
        entry = json.loads(args.entry.read_bytes())
        if (not isinstance(entry["case"], str) or not re.fullmatch("[0-9a-f]{64}", entry["raw_sha256"])
                or entry["trigger"] not in {"first_sat", "elapsed_threshold", "model_report", "parallel_start"}):
            raise ValueError("invalid case binding or trigger")
        record.update(case=entry["case"], raw_sha256=entry["raw_sha256"], trigger=entry["trigger"])
        remaining = args.deadline_monotonic - time.monotonic()
        if remaining <= 0:
            raise Expired
        signal.setitimer(signal.ITIMER_REAL, remaining)
        # Keep a slice of the budget for the model/targeted/fuzz follow-up.
        reserve = min(60.0, max(10.0, remaining * 0.1))
        record["reserve_seconds"] = reserve
        record["status"] = solve(args.raw, entry, args.deadline_monotonic, record,
                                 reserve=reserve)
        # The first verdict is already fixed.  A model attempt has its own
        # solver time limit; it must not turn a sat verdict into a timeout.
        signal.setitimer(signal.ITIMER_REAL, 0)
        if record["status"] in {"sat", "unknown", "timeout"}:
            header = read_header(args.raw)
            if record["status"] == "sat":
                budget = min(90.0, max(1.0, (args.deadline_monotonic - time.monotonic()) * 0.5))
                record["model"] = model_attempt(args.raw, entry, args.deadline_monotonic,
                                                header, budget)
            else:
                preferred = entry.get("target") if entry.get("target_is_declared_output") else None
                targeted = targeted_attempt(args.raw, entry, args.deadline_monotonic,
                                            header, preferred)
                record["targeted"] = targeted
                if targeted.get("status") == "candidate":
                    record["model"] = dict(status="candidate",
                                           assignments=targeted["assignments"],
                                           source="targeted_single_output",
                                           output=targeted["output"])
    except Expired:
        record["status"] = "timeout"
    except Cancelled:
        record.update(status="unknown", reason="cancelled")
    except Exception as exc:
        record.update(status="error", reason=f"{type(exc).__name__}: {exc}")
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    record["finished_monotonic"] = time.monotonic()
    if record["status"] in {"sat", "unsat"} and record["finished_monotonic"] >= args.deadline_monotonic:
        record["status"] = "timeout"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    temp = args.out.with_suffix(".tmp")
    temp.write_text(json.dumps(record, ensure_ascii=True), encoding="utf-8")
    os.replace(temp, args.out)
    return int(record["status"] == "error")


if __name__ == "__main__":
    sys.exit(main())
