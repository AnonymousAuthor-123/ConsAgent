"""Aggregate guarded UNIQUE attempts by frozen case, including interrupted and retried runs."""
import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path


def read(path):
    if path.is_file():
        return json.loads(path.read_bytes())
    return None


def discover(root):
    for directory, children, files in os.walk(root):
        folder = Path(directory)
        if "stage.json" in files:
            yield folder, True
            children.clear()
        elif "run.json" in files or "result.json" in files and "worker" in children:
            yield folder, False
            children.clear()
        else:
            children[:] = [name for name in children if name not in {"worker", "logs", "guards", "receipts"}]


def events(path):
    if not path.is_file():
        return
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            try:
                yield json.loads(line)
            except ValueError:
                if line.endswith("\n"):
                    raise
                # Snapshot taken during an append.


def guard_status(guards, logs):
    reasons = {(g.get("properties") or {}).get("Result") for g in guards}
    if "oom-kill" in reasons:
        return "OOM"
    if "timeout" in reasons:
        return "TIMEOUT"
    # Some units disappear before "systemctl show" records their Result.
    # systemd-run emits the actual termination reason to its own log.
    for path in logs:
        if path.is_file():
            with path.open("rb") as f:
                f.seek(max(0, path.stat().st_size - 16384))
                tail = f.read().lower()
            if b"finished with result: oom-kill" in tail or b"result=oom-kill" in tail:
                return "OOM"
            if b"finished with result: timeout" in tail:
                return "TIMEOUT"
    return None


def describe(root, folder, stage, mode, trial):
    result = read(folder / "result.json") or trial.get("result") or {}
    run = read(folder / "run.json") or {}
    case = trial.get("case") or run.get("case") or result.get("case")
    if not mode:
        mode = ("fixed_indexed_control" if run.get("scheduler") == "fixed_indexed_control" else
                "recovery" if run.get("scheduler") == "indexed_recovery" else
                "prepare" if run.get("prepare_only") else "live")
    worker_guards = [read(p) for p in sorted((folder / "worker").glob("containment*.json"))]
    guards = [g for g in worker_guards or trial.get("worker_guards", []) if g]
    controller = read(stage / trial["guard"]) if trial.get("guard") else None
    controller = controller or trial.get("controller_guard")
    if controller:
        guards.append(controller)
    logs = [folder / "ssh.log"]
    if trial.get("log"):
        logs.append(stage / trial["log"])
    resource = guard_status(guards, logs)
    count, usage, models = Counter(), Counter(), set()
    accepted = []
    last_time = 0
    for e in events(folder / "events.jsonl"):
        kind = e.get("kind")
        count[kind] += 1
        last_time = max(last_time, e.get("time") or 0)
        if kind == "MODEL":
            if e.get("returned_model"):
                models.add(e["returned_model"])
            usage.update({k: v for k, v in (e.get("usage") or {}).items() if type(v) is int})
        if kind == "TOOL" and e.get("ok") and e.get("outcome") == "ACCEPTED":
            accepted.append(dict(tool=e.get("name"), ref=e.get("ref"), turn=e.get("turn"),
                                 remaining_outputs=e.get("open_count")))
    # All sources describe the same attempt. Pick one complete aggregate.
    responses = max(count["MODEL"], result.get("model_responses", 0), trial.get("model_responses", 0))
    if count["MODEL"] < responses or not usage:
        usage = Counter(result.get("usage") or trial.get("reported_usage") or dict(usage))
    stop = result.get("stop_reason")
    verified = (result.get("status") == "UNIQUE" and stop == "verified_all_declared_outputs"
                and result.get("final_open_outputs") == [] and bool(result.get("raw_sha256")))
    if verified:
        outcome = "UNIQUE"
    elif resource:
        outcome = resource
    elif stop == "TIMEOUT":
        outcome = "TIMEOUT"
    elif result.get("error") or trial.get("error") or (result and result.get("status") == "UNIQUE"):
        outcome = "ERROR"
    elif result.get("status") == "PREPARED":
        outcome = "PREPARED"
    elif result:
        outcome = "UNKNOWN"
    elif trial.get("state") == "missing_result" or controller is not None:
        outcome = "ERROR"
    else:
        outcome = "RUNNING"
    attribution = None
    if verified:
        attribution = ("automatic" if not responses else
                       "model_selected_verified_step" if accepted else "verified_after_model_call")
    slice_receipts = Counter()
    for p in (folder / "worker" / "slice-proofs").glob("*.json"):
        record = read(p)
        if record and record.get("raw_sha256") == (result.get("raw_sha256") or run.get("raw_sha256")):
            attempts = record.get("attempts", [])
            if attempts:
                slice_receipts[",".join(str(a["status"]) for a in attempts)] += 1
    return dict(case=case, path=folder.relative_to(root).as_posix(), mode=mode, outcome=outcome,
                attempt=trial.get("attempt"), started=trial.get("started"), finished=trial.get("finished") or last_time,
                raw_sha256=result.get("raw_sha256") or run.get("raw_sha256"), stop_reason=stop,
                error=result.get("error") or trial.get("error"), guard_failure=resource,
                unique_attribution=attribution, proof_source=result.get("proof_source"), accepted=accepted,
                initial_open_outputs=result.get("initial_open_outputs"), final_open_outputs=result.get("final_open_outputs"),
                verified_known_initial=result.get("verified_known_initial"), verified_known_final=result.get("verified_known_final"),
                distinct_saved_slice_receipts=dict(slice_receipts), scheduler=run.get("scheduler"),
                model_entry_open_outputs=result.get("model_entry_open_outputs"), wall_seconds=result.get("wall_seconds"),
                model_requests=max(count["MODEL_REQUEST"], result.get("model_requests", 0)),
                model_responses=responses, transport_retries=count["API_RETRY"], reported_usage=dict(usage),
                returned_models=sorted(models | set(result.get("returned_models") or [])),
                guard_exit_codes=[g.get("exit_code") for g in guards], worker_gib=trial.get("worker_gib"))


def summarize(root, manifest):
    if isinstance(manifest, dict) and "sample" in manifest:
        raise ValueError("This report is for UNIQUE-only stages; portfolio case results are in batch.json")
    by_case = {row["case"]: [] for row in manifest}
    if not manifest or len(by_case) != len(manifest):
        raise ValueError("empty manifest or duplicate case ID")
    other = []
    for folder, is_stage in discover(root):
        if is_stage:
            mode = read(folder / "stage.json")["mode"]
            if mode == "portfolio":
                raise ValueError(f"Portfolio results are in {folder / 'batch.json'}; use a UNIQUE-only root here")
            trials = {}
            for p in (folder / "receipts").glob("*.json"):
                trial = read(p)
                trials[folder / trial["case_dir"]] = trial
            for data in (folder / "cases").glob("*"):
                if data.is_dir():
                    trials.setdefault(data, {})
        else:
            mode, trials = None, {folder: {}}
        for data, trial in trials.items():
            info = describe(root, data, folder, mode, trial)
            if info["case"] in by_case:
                by_case[info["case"]].append(info)
            else:
                other.append(info["path"])
    cases = []
    attempts_by_status, total_usage, combination, attributions = Counter(), Counter(), defaultdict(Counter), Counter()
    for row in manifest:
        case = row["case"]
        attempts = sorted(by_case[case], key=lambda a: (a["mode"] != "prepare", a["started"] or a["finished"] or 0, a["path"]))
        proofs = [a for a in attempts if a["outcome"] == "UNIQUE"]
        # Prefer an already sufficient deterministic proof for case attribution.
        best = next((a for a in proofs if a["unique_attribution"] == "automatic"), None)
        main_attempts = [a for a in attempts if a["mode"] != "fixed_indexed_control"]
        best = best or next(iter(proofs), None) or next(iter(reversed(main_attempts or attempts)), None)
        outcome = best["outcome"] if best else "NOT_STARTED"
        if len({a["raw_sha256"] for a in attempts if a["raw_sha256"]}) > 1:
            outcome = "IDENTITY_ERROR"
        attribution = best["unique_attribution"] if outcome == "UNIQUE" else None
        if attribution:
            attributions[attribution] += 1
        cost = Counter()
        for a in attempts:
            attempts_by_status[a["outcome"]] += 1
            cost.update(a["reported_usage"])
        total_usage.update(cost)
        combination[row["status"]][outcome] += 1
        cases.append(dict(case=case, historical_status=row["status"], outcome=outcome,
                          unique_attribution=attribution, selected_attempt=best["path"] if best else None,
                          attempts=attempts, usage_all_attempts=dict(cost)))
    return dict(cases_total=len(cases), cases_started=sum(bool(c["attempts"]) for c in cases),
                cases_by_outcome=dict(Counter(c["outcome"] for c in cases)), unique_attribution=dict(attributions),
                attempts_by_outcome=dict(attempts_by_status), historical_by_outcome=dict(combination),
                model_requests=sum(a["model_requests"] for c in cases for a in c["attempts"]),
                model_responses=sum(a["model_responses"] for c in cases for a in c["attempts"]),
                reported_usage_all_attempts=dict(total_usage), unexpected_attempts=sorted(other), cases=cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error("--root does not exist")
    report = summarize(args.root.resolve(), read(args.manifest))
    tmp = args.out.with_name(args.out.name + ".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(args.out)
    print(json.dumps({k:v for k,v in report.items() if k != "cases"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
