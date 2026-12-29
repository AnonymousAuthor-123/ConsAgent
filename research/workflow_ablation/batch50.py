"""Schedule fresh UNIQUE jobs in separate guarded controller and worker units."""
import argparse
from collections import Counter
import concurrent.futures
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
ROOT = RESEARCH.parent
GUARD = RESEARCH / "resource_guard" / "bounded_run.py"
RAW = RESEARCH / "dataset" / "circom"
GIB = 1024 ** 3
sys.path.insert(0, str(GUARD.parent))
from bounded_run import environment, require_containment


def read(path):
    try:
        return json.loads(path.read_bytes()) if path.is_file() else None
    except (OSError, ValueError):
        # A guard may be replacing its receipt as the controller inspects it.
        return None


def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def memory_for(size):
    for mib, gib in ((32, 8), (100, 16), (320, 26), (640, 42)):
        if size <= mib * 1024 ** 2:
            return gib
    return 86


def active(unit):
    cmd = ["systemctl", "--user", "show", unit, "-p", "ActiveState", "--value"]
    state = subprocess.run(cmd, env=environment(), capture_output=True, text=True, timeout=10)
    if state.returncode and "not found" not in state.stderr.lower():
        raise RuntimeError(f"cannot check service {unit}: {state.stderr.strip()}")
    return state.stdout.strip() in {"active", "activating", "deactivating", "reloading"}


def stop_portfolio_children(trial):
    # Called only after this attempt's controller guard has exited. Its worker
    # services can outlive it if it died during proof collection.
    for suffix in ("-uw", "-ev"):
        unit = trial["unit"] + suffix
        if active(unit):
            subprocess.run(["systemctl", "--user", "stop", unit], env=environment(),
                           capture_output=True, timeout=30)
            if active(unit):
                raise RuntimeError(f"case worker still active: {unit}")


def finish(folder, trial):
    data = folder / trial["case_dir"]
    guard = read(folder / trial["guard"])
    result = read(data / "result.json")
    unique_dir = data
    if "expected_sha256" in trial:
        stop_portfolio_children(trial)
        unique_dir = data / "unique"
        if result and (result.get("case") != trial["case"]
                       or result.get("raw_sha256") != trial["expected_sha256"]):
            result = dict(case=trial["case"], status="ERROR", stop_reason="IDENTITY_ERROR",
                          observed_raw_sha256=result.get("raw_sha256"))
    worker_guards = [g for g in (read(p) for p in sorted(
        (unique_dir / "worker").glob("containment-*.json"))) if g]
    if "expected_sha256" in trial:
        evidence_guard = read(data / "evidence" / "containment.json")
        if evidence_guard:
            worker_guards.append(evidence_guard)
    # Aggregate billed usage even when a process died between response and final result.
    usage = {}
    replies = 0
    events = unique_dir / "events.jsonl"
    if events.exists():
        with events.open(encoding="utf-8") as rows:
            for line in rows:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if entry.get("kind") == "MODEL":
                    replies += 1
                    for key, n in entry.get("usage", {}).items():
                        if type(n) is int:
                            usage[key] = usage.get(key, 0) + n
    trial.update(controller_guard=guard, worker_guards=worker_guards, result=result,
                 model_responses=replies, reported_usage=usage, finished=time.time())
    trial["state"] = "finished" if result else "missing_result"
    save(folder / "receipts" / (trial["id"] + ".json"), trial)
    return trial


def command_for(folder, trial, args):
    data = folder / trial["case_dir"]
    runner = "portfolio.py" if args.mode == "portfolio" else "run.py"
    command = [sys.executable, str(GUARD), "--seconds", str(args.seconds + 40),
               "--memory", str(2 * GIB), "--unit", trial["unit"], "--receipt", str(folder / trial["guard"]),
               "--", sys.executable, str(HERE / runner), "--case", trial["case"], "--run", str(data),
               "--seconds", str(args.seconds), "--worker-memory-gib", str(trial["worker_gib"])]
    if args.mode == "portfolio":
        command.extend(["--expected-sha256", trial["expected_sha256"],
                        "--evidence-memory-gib", str(args.evidence_memory_gib),
                        "--model-memory-gib", str(args.model_memory_gib),
                        "--unit-prefix", trial["unit"]])
        if args.candidate_root:
            command.extend(["--candidate-inbox", str(args.candidate_root / trial["case"])])
        if args.no_model:
            command.append("--no-model")
        if args.no_rules:
            command.append("--no-rules")
        if args.model_driven:
            command.append("--model-driven")
    if args.mode == "recovery":
        command.append("--indexed-recovery")
    if args.mode == "prepare":
        command.append("--prepare-only")
    return command


def run_one(folder, trial, args):
    command = command_for(folder, trial, args)
    with (folder / trial["log"]).open("x") as output:
        if args.mode == "portfolio":
            # A restarted dispatcher must not inspect sibling units while a
            # surviving previous launcher is still registering its service.
            with (folder / "receipts" / (trial["id"] + ".lease")).open("a") as lease:
                fcntl.flock(lease, fcntl.LOCK_EX)
                proc = subprocess.run(command, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT,
                                      pass_fds=(lease.fileno(),))
        else:
            proc = subprocess.run(command, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT)
    trial["launcher_exit"] = proc.returncode
    return finish(folder, trial)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--mode", choices=["prepare", "live", "recovery", "portfolio"], required=True)
    parser.add_argument("--seconds", type=int, help="Per-case wall seconds (portfolio 1800, other modes 360)")
    parser.add_argument("--evidence-memory-gib", type=int, help="Portfolio evidence worker budget, default 16")
    parser.add_argument("--model-memory-gib", type=int, help="Portfolio counterexample model budget, default 4")
    parser.add_argument("--worker-memory-gib", type=int,
                        help="Optional uniform UNIQUE worker budget (overrides size-based default)")
    parser.add_argument("--no-model", action="store_true",
                        help="Ablation: disable every LLM branch (UNIQUE uses fixed packing rules)")
    parser.add_argument("--no-rules", action="store_true",
                        help="Ablation: keep the model but disable the structural packing rules")
    parser.add_argument("--model-driven", action="store_true",
                        help="Ablation: no automatic rules/advance; the model explicitly drives every action")
    parser.add_argument("--reserve-gib", type=int,
                        help="Optional scheduler reservation per case; unit caps are unchanged")
    parser.add_argument("--candidate-root", type=Path,
                        help="Optional root of case-specific supplied candidate inboxes")
    parser.add_argument("--jobs", type=int, default=16)
    parser.add_argument("--memory-gib", type=int, default=800)
    parser.add_argument("--include", help="Comma-separated case IDs")
    parser.add_argument("--retry-failed", action="store_true", help="Start a new attempt for prior infrastructure failures")
    args = parser.parse_args()
    portfolio = args.mode == "portfolio"
    if args.seconds is None:
        args.seconds = 1800 if portfolio else 360
    if not portfolio and any(x is not None for x in (args.evidence_memory_gib,
                                                     args.model_memory_gib, args.candidate_root)):
        parser.error("evidence and model options require --mode portfolio")
    if portfolio:
        if args.evidence_memory_gib is None:
            args.evidence_memory_gib = 16
        if args.model_memory_gib is None:
            args.model_memory_gib = 4
        if not all(1 <= x <= 200 for x in (args.evidence_memory_gib, args.model_memory_gib)):
            parser.error("invalid portfolio worker memory")
        if args.candidate_root:
            args.candidate_root = args.candidate_root.resolve()
    if (args.no_model or args.no_rules or args.model_driven) and not portfolio:
        parser.error("ablation flags require --mode portfolio")
    if args.model_driven and (args.no_model or args.no_rules):
        parser.error("--model-driven is mutually exclusive with --no-model/--no-rules")
    if args.worker_memory_gib is not None and not 1 <= args.worker_memory_gib <= 200:
        parser.error("invalid worker memory")
    if args.reserve_gib is not None and not 1 <= args.reserve_gib <= 800:
        parser.error("invalid reservation")
    if args.seconds < 1 or args.jobs < 1 or not 1 <= args.memory_gib <= 800:
        parser.error("invalid resource limits")
    require_containment()
    cohort = read(args.manifest)
    if portfolio:
        if not isinstance(cohort, dict) or not isinstance(cohort.get("sample"), list):
            parser.error("portfolio requires a frozen manifest with sample and input_sha256")
        ids = cohort["sample"]
    else:
        if not isinstance(cohort, list) or not cohort:
            parser.error("expected a nonempty array of cases")
        ids = [row["case"] for row in cohort]
    if (not ids or any(not isinstance(c, str) or not re.fullmatch(r"k[0-9]+", c) for c in ids)
            or len(ids) != len(set(ids))):
        parser.error("invalid or duplicate case IDs")
    if portfolio:
        hashes = cohort.get("input_sha256")
        if (not isinstance(hashes, dict) or set(hashes) != set(ids)
                or any(not isinstance(h, str) or not re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes.values())):
            parser.error("invalid frozen input hashes")
        cohort = [dict(case=case, status=None, expected_sha256=hashes[case]) for case in ids]
    selected = set(args.include.split(",")) if args.include else set(ids)
    if not selected <= set(ids):
        parser.error("included case missing from manifest")
    folder = args.run.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    handle = (folder / "dispatcher.lock").open("a")
    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    for sub in ("cases", "receipts", "guards", "logs"):
        (folder / sub).mkdir(exist_ok=True)
    specs = []
    for row in cohort:
        case = row["case"]
        if case in selected:
            raw = RAW / (case + ".r1cs")
            if portfolio and not raw.is_file():
                parser.error(f"missing frozen input: {case}")
            size = raw.stat().st_size if raw.is_file() else 0
            indexed_gib = 4 if size <= 640 * 1024**2 else 8
            spec = dict(case=case, historical_status=row["status"], bytes=size,
                        worker_gib=(args.worker_memory_gib if args.worker_memory_gib is not None
                                    else indexed_gib if args.mode == "recovery" else memory_for(size)))
            if portfolio:
                spec["expected_sha256"] = row["expected_sha256"]
            specs.append(spec)
    # Both sibling worker limits are reserved before admitting a case, so a
    # timer or SAT signal can start the second lane immediately.
    case_overhead_gib = 2 + ((args.evidence_memory_gib + args.model_memory_gib) if portfolio else 0)
    for spec in specs:
        spec["reserve_gib"] = (args.reserve_gib if args.reserve_gib is not None
                               else spec["worker_gib"] + case_overhead_gib)
    if max(s["reserve_gib"] for s in specs) > args.memory_gib:
        parser.error("one case exceeds scheduler memory capacity")
    identity = dict(mode=args.mode, seconds=args.seconds, manifest_sha256=hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
                    controller_sha256=hashlib.sha256((HERE / "run.py").read_bytes()).hexdigest(),
                    cases=sorted(specs, key=lambda s:s["case"]))
    if portfolio:
        identity.update(evidence_memory_gib=args.evidence_memory_gib,
                        model_memory_gib=args.model_memory_gib,
                        candidate_root=str(args.candidate_root) if args.candidate_root else None,
                        portfolio_code_sha256={name: hashlib.sha256((HERE / name).read_bytes()).hexdigest()
                                               for name in ("batch50.py", "portfolio.py", "portfolio_remote.py",
                                                            "review_worker.py", "full_decision.py", "evidence_lane.py",
                                                            "counterexample.py", "counterexample_model.py")})
    manifest = folder / "stage.json"
    old = read(manifest)
    if old is None:
        save(manifest, identity)
    elif old != identity:
        parser.error("stage identity changed; choose a new directory")
    prior = {}
    for p in sorted((folder / "receipts").glob("*.json")):
        trial = read(p)
        prior[trial["case"]] = trial
    pending = sorted(specs, key=lambda s:(s["bytes"], s["case"]))
    completed = {}
    results = {}
    def record_result(trial):
        completed[trial["case"]] = trial["id"]
        if portfolio:
            result = trial.get("result") or {}
            results[trial["case"]] = dict(status=result.get("status", "ERROR"),
                                         stop_reason=result.get("stop_reason", trial["state"]),
                                         full_check_status=result.get("full_check_status"),
                                         raw_sha256=result.get("raw_sha256"),
                                         attempt=trial["id"])
    # On restart, first settle any launched sibling units. The batch cgroup is
    # not the parent of their services, so a lost dispatcher need not stop them.
    for spec in list(pending):
        case = spec["case"]
        trial = prior.get(case)
        if not trial:
            continue
        if trial["state"] == "started":
            if portfolio:
                with (folder / "receipts" / (trial["id"] + ".lease")).open("a") as lease:
                    fcntl.flock(lease, fcntl.LOCK_EX)
            else:
                time.sleep(max(0, min(5, 5 + trial["started"] - time.time())))
            while active(trial["unit"]):
                time.sleep(2)
            trial = finish(folder, trial)
        result = trial.get("result") or {}
        infrastructure = {"WORKFLOW_ERROR", "API_TRANSPORT_ERROR", "API_UNAVAILABLE", "API_TIMEOUT", "API_PROTOCOL_ERROR"}
        retryable = result.get("stop_reason") in infrastructure
        if portfolio:
            retryable = result.get("status") in {"UNKNOWN", "ERROR"} and (
                retryable or result.get("unique_stop_reason") in infrastructure
                or result.get("full_check_status") == "error" or result.get("pair_check_status") == "ERROR")
        if result and not (args.retry_failed and retryable):
            record_result(trial)
            pending.remove(spec)

    snapshot = folder / "batch.json"
    running = {}
    used = 0
    stage_name = uuid.uuid5(uuid.NAMESPACE_URL, str(folder)).hex[:12]
    def update():
        batch_state = dict(mode=args.mode, selected=len(specs), jobs=args.jobs, memory_gib=args.memory_gib,
                           running={s["case"]:s["id"] for s in running.values()},
                           reserved_gib=used, completed=completed, pending=[s["case"] for s in pending],
                           updated=time.time())
        if portfolio:
            batch_state.update(case_results=results,
                               outcome_counts=dict(Counter(row["status"] for row in results.values())),
                               full_check_counts=dict(Counter(row["full_check_status"] for row in results.values()
                                                              if row["full_check_status"] is not None)))
        save(snapshot, batch_state)

    def admit(spec):
        nonlocal used
        pending.remove(spec)
        case = spec["case"]
        attempt = prior.get(case, {}).get("attempt", 0) + 1
        tag = f"{case}-a{attempt:04d}"
        trial = dict(**spec, id=tag, attempt=attempt, started=time.time(), state="started",
                     case_dir="cases/"+tag, log="logs/"+tag+".log", guard="guards/"+tag+".json",
                     unit="consagent-"+stage_name+"-"+tag)
        save(folder / "receipts" / (tag + ".json"), trial)
        used += spec["reserve_gib"]
        return tag, trial

    if portfolio:
        # Non-blocking launch: one Popen per case, polled by the main loop.
        # Long-lived worker threads proved able to disappear and leave their
        # futures unresolved, which silently serialized the whole campaign.
        live = {}
        while pending or running:
            while len(running) < args.jobs:
                spec = next((s for s in pending if used + s["reserve_gib"] <= args.memory_gib), None)
                if not spec:
                    break
                tag, trial = admit(spec)
                lease = (folder / "receipts" / (tag + ".lease")).open("a")
                fcntl.flock(lease.fileno(), fcntl.LOCK_EX)
                output = (folder / trial["log"]).open("xb")
                try:
                    proc = subprocess.Popen(command_for(folder, trial, args), cwd=ROOT,
                                            stdout=output, stderr=subprocess.STDOUT,
                                            pass_fds=(lease.fileno(),))
                except Exception as exc:
                    trial["error"] = f"{type(exc).__name__}: {exc}"
                    output.close()
                    lease.close()
                    used -= trial["reserve_gib"]
                    try:
                        record_result(finish(folder, trial))
                    except Exception:
                        record_result(trial)
                    continue
                running[tag] = trial
                live[tag] = dict(proc=proc, output=output, lease=lease)
            update()
            if not live and pending:
                time.sleep(0.5)
                continue
            time.sleep(0.2)
            for tag, entry in list(live.items()):
                if entry["proc"].poll() is None:
                    continue
                entry["output"].close()
                entry["lease"].close()
                trial = running.pop(tag)
                trial["launcher_exit"] = entry["proc"].returncode
                try:
                    record = finish(folder, trial)
                except Exception as exc:
                    trial["error"] = f"{type(exc).__name__}: {exc}"
                    try:
                        record = finish(folder, trial)
                    except Exception:
                        record = trial
                record_result(record)
                used -= trial["reserve_gib"]
                del live[tag]
                print(record["id"], (record.get("result") or {}).get("stop_reason", record["state"]), flush=True)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {}
            while pending or futures:
                while len(futures) < args.jobs:
                    spec = next((s for s in pending if used + s["reserve_gib"] <= args.memory_gib), None)
                    if not spec:
                        break
                    tag, trial = admit(spec)
                    futures[pool.submit(run_one, folder, trial, args)] = trial
                update()
                if futures:
                    done, _ = concurrent.futures.wait(futures, return_when=concurrent.futures.FIRST_COMPLETED)
                    for future in done:
                        trial = futures.pop(future)
                        try:
                            record = future.result()
                        except Exception as exc:
                            trial["error"] = f"{type(exc).__name__}: {exc}"
                            record = finish(folder, trial)
                        record_result(record)
                        used -= trial["reserve_gib"]
                        print(record["id"], (record.get("result") or {}).get("stop_reason", record["state"]), flush=True)
    update()
    print(f"{len(completed)}/{len(specs)} finished", flush=True)


if __name__ == "__main__":
    main()
