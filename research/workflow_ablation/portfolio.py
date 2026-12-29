"""Coordinate one frozen circuit's UNIQUE analysis and independent NONUNIQUE checks."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
GUARD = RESEARCH / "resource_guard" / "bounded_run.py"
sys.path.insert(0, str(GUARD.parent))
from bounded_run import environment, require_containment
from counterexample import read_header


def read(path):
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return None


def save(path, record):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, indent=2), encoding="utf-8")
    temporary.replace(path)


def in_window(record, clock, start, end):
    stamp = record.get(clock)
    return type(stamp) in (int, float) and math.isfinite(stamp) and start <= stamp <= end


def unique_signal(folder, name, args, start, end):
    signal_record = read(folder / name)
    if signal_record is None:
        return None
    if (signal_record["case"], signal_record["raw_sha256"]) != (args.case, args.expected_sha256):
        raise ValueError("UNIQUE notification belongs to a different circuit")
    if not in_window(signal_record, "observed_monotonic", start, end):
        return None
    ref = signal_record["ref"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+\.json", ref):
        raise ValueError("invalid worker receipt path")
    original = read(folder / ref)
    if not original:
        raise ValueError("missing worker receipt")
    response = original.get("result", original)
    value = response.get("value") or {}
    state = value.get("state", value)
    if not response.get("ok") or state.get("raw_sha256") != args.expected_sha256:
        raise ValueError("unbound worker receipt")
    if name == "unique-proof.json":
        if (state.get("status") != "UNIQUE" or state.get("open_outputs") != []
                or signal_record.get("stop_reason") != "verified_all_declared_outputs"):
            raise ValueError("incomplete UNIQUE evidence")
        return signal_record
    args_used = original["arguments"]
    if (original.get("name") != "try_slice" or value.get("solver_status") != "sat"
            or value.get("outcome") != "OPEN" or value.get("target") != signal_record["target"]
            or args_used.get("target") != value["target"]):
        raise ValueError("notification does not reference an actual SAT slice")
    return dict(signal_record, rows=args_used["rows"])


def report_signal(folder, args, start, end):
    record = read(folder / "unique" / "nonunique-report-latest.json")
    if record is None:
        return None
    if (record.get("case"), record.get("raw_sha256")) != (args.case, args.expected_sha256):
        raise ValueError("NONUNIQUE report belongs to a different circuit")
    if not in_window(record, "observed_monotonic", start, end):
        return None
    return record


def model_lane_pair(folder, args, start, end):
    """Adopt the model lane's own legacy-checker receipt.

    submit() calls the same two-parser checker as the evidence lane, so a
    verified model bundle is already checker-admitted.  It must remain usable
    when the evidence lane dies (for example, an OOM in the full query) before
    it consumes the published candidate.
    """
    lane = folder / "evidence" / "model-lane"
    result = read(lane / "result.json") or {}
    if (result.get("status") != "NONUNIQUE_VERIFIED"
            or result.get("raw_sha256") != args.expected_sha256
            or not in_window(result, "finished_monotonic", start, end)):
        return None
    evidence = result.get("evidence") or {}
    bundle = Path(evidence.get("bundle") or "")
    if (bundle.parent.parent != lane or not re.fullmatch(r"verify-[0-9]{3}", bundle.parent.name)
            or bundle.name != "bundle.json"):
        raise ValueError("unbound model counterexample evidence")
    proof_path = bundle.parent / "result.json"
    proof = read(proof_path) or {}
    bundle_files = read(bundle) or {}
    if (proof.get("raw_sha256") != args.expected_sha256
            or proof.get("status") != "NONUNIQUE_VERIFIED"
            or not (proof.get("independent") or {}).get("different_outputs")
            or bundle_files.get("circuit.r1cs") != args.expected_sha256
            or bundle_files.get("result.json") != hashlib.sha256(proof_path.read_bytes()).hexdigest()
            or evidence.get("sha256") != hashlib.sha256(bundle.read_bytes()).hexdigest()):
        raise ValueError("unbound model counterexample evidence")
    return evidence


def conclusions(folder, args, start, end):
    unique = unique_signal(folder / "unique", "unique-proof.json", args, start, end)
    checked = read(folder / "evidence" / "checked" / "result.json") or {}
    pair = model_lane_pair(folder, args, start, end)
    if checked.get("status") == "NONUNIQUE_VERIFIED" and in_window(checked, "finished_monotonic", start, end):
        bundle = folder / "evidence" / "checked" / "certificate" / "bundle.json"
        proof = read(bundle.parent / "result.json") or {}
        bundle_files = read(bundle) or {}
        if (checked.get("raw_sha256") != args.expected_sha256 or proof.get("raw_sha256") != args.expected_sha256
                or proof.get("status") != "NONUNIQUE_VERIFIED" or not proof["independent"]["different_outputs"]
                or Path(checked["evidence"]["bundle"]) != bundle
                or bundle_files.get("circuit.r1cs") != args.expected_sha256
                or bundle_files.get("result.json") != hashlib.sha256((bundle.parent / "result.json").read_bytes()).hexdigest()
                or checked["evidence"]["sha256"] != hashlib.sha256(bundle.read_bytes()).hexdigest()):
            raise ValueError("unbound counterexample evidence")
        pair = checked["evidence"]
    full = read(folder / "evidence" / "full-result.json") or {}
    if full and (full.get("case") != args.case or full.get("raw_sha256") != args.expected_sha256):
        raise ValueError("unbound full-circuit result")
    answer = full.get("status")
    if answer in ("sat", "unsat"):
        if not full.get("coverage", {}).get("complete") or not full.get("query_sha256"):
            raise ValueError("incomplete full-circuit decision")
        if not in_window(full, "finished_monotonic", start, end):
            answer = "timeout"
    if (unique and pair) or (unique and answer == "sat") or (pair and answer == "unsat"):
        status, reason = "EVIDENCE_CONFLICT", "conflicting_evidence"
    elif pair:
        status, reason = "NONUNIQUE_VERIFIED", "full_pair_checked"
    elif unique:
        status, reason = "UNIQUE", "verified_all_declared_outputs"
    else:
        status, reason = "UNKNOWN", None
    checked_status = checked.get("status")
    if pair is not None and checked_status != "NONUNIQUE_VERIFIED":
        checked_status = "model_lane_checked"
    return dict(status=status, stop_reason=reason, unique_receipt=unique and unique["ref"],
                evidence=pair, full_check_status=answer, pair_check_status=checked_status)


def build_entry(case, raw_sha256, now, header, report=None):
    """Build the single NONUNIQUE entry; both branches start in parallel."""
    sources = ["parallel_start"]
    hypothesis = None
    if report is not None:
        sources.append("model_report")
        hypothesis = dict(source="model_report", report_id=report.get("report_id"),
                          report_path=report.get("report_path"),
                          reason=report.get("reason"), rows=report.get("rows"),
                          affected_outputs=report.get("affected_outputs"))
    return dict(case=case, raw_sha256=raw_sha256,
                trigger="parallel_start", sources=sources,
                opened_monotonic=now, target=None, rows=[],
                source_receipt=None, slice_solver_status=None,
                target_is_declared_output=False, hypothesis=hypothesis,
                hint_effect="UNIQUE and the independent counterexample branch run from the start; a later report is an optional lead, never a trigger")


def child(stack, command, log):
    handle = stack.enter_context(log.open("xb"))
    return subprocess.Popen(command, stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)


def stop_children(children, units):
    # Guard launchers and worker services can be in sibling systemd units.
    # Reap launchers first so they cannot register a new unit after cleanup.
    def stop_group(proc, sig):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            pass

    for proc in children:
        stop_group(proc, signal.SIGTERM)
    for proc in children:
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            stop_group(proc, signal.SIGKILL)
            proc.wait(timeout=3)
        # The controller can finish before its worker launcher has registered.
        stop_group(proc, signal.SIGKILL)
    for unit in units:
        state = subprocess.run(["systemctl", "--user", "show", unit, "-p", "ActiveState", "--value"],
                               env=environment(), capture_output=True, text=True, timeout=5)
        if state.stdout.strip() in {"active", "activating", "deactivating", "reloading"}:
            subprocess.run(["systemctl", "--user", "stop", unit], env=environment(),
                           stdout=subprocess.DEVNULL, check=True, timeout=6)
        elif state.returncode and "not found" not in state.stderr.lower():
            raise RuntimeError("cannot determine state of worker unit " + unit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--candidate-inbox", type=Path)
    parser.add_argument("--worker-memory-gib", type=int, default=8)
    parser.add_argument("--evidence-memory-gib", type=int, default=16)
    parser.add_argument("--model-memory-gib", type=int, default=4)
    parser.add_argument("--seconds", type=int, default=1800)
    parser.add_argument("--unit-prefix", required=True)
    parser.add_argument("--no-model", action="store_true",
                        help="Ablation: no LLM in either branch; UNIQUE uses fixed packing rules")
    parser.add_argument("--no-rules", action="store_true",
                        help="Ablation: keep the model but hide try_packing and skip the fixed rule pre-pass")
    parser.add_argument("--model-driven", action="store_true",
                        help="Ablation: no automatic rules/advance; the model explicitly drives every action")
    args = parser.parse_args()
    if not re.fullmatch(r"k[0-9]+", args.case) or not re.fullmatch(r"[0-9a-f]{64}", args.expected_sha256):
        parser.error("a frozen case ID and raw SHA-256 are required")
    if not all(1 <= size <= 200 for size in (args.worker_memory_gib,
                                             args.evidence_memory_gib,
                                             args.model_memory_gib)):
        parser.error("invalid memory limits")
    group = require_containment()["cgroup"]
    if (not re.fullmatch(r"consagent-[a-zA-Z0-9_-]{1,180}", args.unit_prefix)
            or Path(group).name != args.unit_prefix + ".service"):
        parser.error("unit-prefix must identify this case's own controller service")
    folder = args.run.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "evidence").mkdir()
    inbox = args.candidate_inbox.resolve() if args.candidate_inbox else folder / "candidates"
    raw = RESEARCH / "dataset" / "circom" / (args.case + ".r1cs")
    start = time.monotonic()
    end = start + args.seconds
    save(folder / "run.json", dict(case=args.case, raw_sha256=args.expected_sha256, seconds=args.seconds,
         started_wall=time.time(), started_monotonic=start,
         deadline_monotonic=end, candidate_inbox=str(inbox), scheduler="consagent"))
    cancelled = False

    def interrupt(signum, frame):
        nonlocal cancelled
        cancelled = True

    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, interrupt)
    children = []
    uw, ev, mv = (args.unit_prefix + suffix for suffix in ("-uw", "-ev", "-md"))
    review_units = [ev]
    evidence_attempt = 1
    entry = None
    last_report_id = None
    outcome = dict(status="UNKNOWN", stop_reason=None, full_check_status=None)
    shutdown_reason = "TIMEOUT"
    error = None
    cleanup_error = None
    with ExitStack() as stack:
        try:
            unique = child(stack, [sys.executable, str(HERE / "run.py"), "--case", args.case, "--run",
                            str(folder / "unique"), "--expected-raw-sha256", args.expected_sha256,
                            "--seconds", str(args.seconds), "--deadline-monotonic", str(end),
                            "--worker-unit", uw, "--worker-memory-gib", str(args.worker_memory_gib),
                            "--publish-decisions"] + (["--model-unavailable"] if args.no_model else [])
                            + (["--no-structural-rules"] if args.no_rules else [])
                            + (["--model-driven"] if args.model_driven else []),
                    folder / "unique.log")
            children.append(unique)
            try:
                header = read_header(raw)
            except (OSError, ValueError):
                header = None
            entry = build_entry(args.case, args.expected_sha256, start, header)
            entry_path = folder / "evidence" / "entry.json"
            save(entry_path, entry)
            def start_review(attempt):
                suffix = "" if attempt == 1 else "-r%d" % attempt
                unit = ev + suffix
                receipt = folder / "evidence" / ("containment.json" if attempt == 1
                                                 else "containment-r%d.json" % attempt)
                log = folder / ("evidence.log" if attempt == 1 else "evidence-r%d.log" % attempt)
                process = child(stack, [sys.executable, str(GUARD), "--seconds", str(end-start+3),
                               "--memory", str(args.evidence_memory_gib * 1024**3), "--unit", unit,
                               "--receipt", str(receipt), "--",
                               sys.executable, str(HERE / "review_worker.py"), "--raw", str(raw),
                               "--entry", str(entry_path), "--inbox", str(inbox),
                               "--deadline-monotonic", str(end)]
                              + (["--lane-only"] if attempt > 1 or args.model_driven else []), log)
                return unit, process

            review = start_review(1)[1]
            children.append(review)
            if not args.no_model:
                model = child(stack, [sys.executable, str(GUARD), "--seconds", str(end-start+3),
                              "--memory", str(args.model_memory_gib * 1024**3), "--unit", mv,
                              "--receipt", str(folder / "evidence" / "model-containment.json"), "--",
                              sys.executable, str(HERE / "counterexample_model.py"), "--raw", str(raw),
                              "--entry", str(entry_path), "--inbox", str(inbox),
                              "--run", str(folder / "evidence" / "model-lane"),
                              "--deadline-monotonic", str(end)], folder / "model.log")
                children.append(model)
            while not cancelled:
                outcome = conclusions(folder, args, start, end)
                now = time.monotonic()
                if outcome["stop_reason"] or now >= end:
                    break
                report = report_signal(folder, args, start, end)
                if report is not None and report.get("report_id") != last_report_id:
                    last_report_id = report.get("report_id")
                    save(folder / "evidence" / "hypothesis.json", report)
                    if entry is not None and "model_report" not in entry.get("sources", []):
                        entry["sources"] = entry.get("sources", []) + ["model_report"]
                        save(folder / "evidence" / "entry.json", entry)
                # A unit OOM kills both the full query and the candidate checker.
                # That is an infrastructure failure, not a verdict: restart the
                # evidence worker (fresh unit) while the case still has budget.
                if (review.poll() is not None and evidence_attempt < 3
                        and time.monotonic() < end - 30):
                    evidence_attempt += 1
                    unit, review = start_review(evidence_attempt)
                    review_units.append(unit)
                    children.append(review)
                if entry and all(p.poll() is not None for p in children):
                    shutdown_reason = "branches_finished"
                    break
                time.sleep(min(0.1, max(0.0, end - time.monotonic())))
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            error = f"{type(exc).__name__}: {exc}"
        finally:
            try:
                stop_children(children, tuple([uw, mv] + review_units))
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                cleanup_error = f"{type(exc).__name__}: {exc}"
            try:
                # A second proof may already have committed between the first
                # receipt and cancellation. Inspect both after writers stop.
                outcome = conclusions(folder, args, start, end)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as exc:
                error = f"{type(exc).__name__}: {exc}"
                outcome = dict(status="UNKNOWN", stop_reason="WORKFLOW_ERROR", full_check_status=None)
    if entry and not outcome["stop_reason"] and not cancelled:
        full_record = read(folder / "evidence" / "full-result.json") or {}
        if not full_record or full_record.get("reason") == "cancelled":
            outcome["full_check_status"] = "disabled" if args.model_driven else ("timeout" if time.monotonic() >= end else "error")
    if not outcome["stop_reason"]:
        outcome["stop_reason"] = "WORKFLOW_ERROR" if error else ("CANCELLED" if cancelled else shutdown_reason)
    unique_end = read(folder / "unique" / "result.json") or {}
    outcome.update(case=args.case, raw_sha256=args.expected_sha256, error=error, cleanup_error=cleanup_error,
                   trigger=entry and entry["trigger"],
                   entry_sources=entry and entry.get("sources"),
                   hypothesis=(str(folder / "evidence" / "hypothesis.json")
                               if (folder / "evidence" / "hypothesis.json").is_file() else None),
                   unique_stop_reason=unique_end.get("stop_reason"), wall_seconds=time.monotonic()-start)
    save(folder / "result.json", outcome)
    print(json.dumps(outcome), flush=True)
    return int(bool(error or cleanup_error) or outcome["status"] == "EVIDENCE_CONFLICT")


if __name__ == "__main__":
    sys.exit(main())
