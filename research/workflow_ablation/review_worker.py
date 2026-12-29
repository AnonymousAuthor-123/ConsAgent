"""Run the independent full-circuit check and the legacy pair checker in one bounded unit."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "resource_guard"))
from bounded_run import require_containment

from counterexample import pair_valid, read_header
from indexed_r1cs import IndexedR1CS


def publish_pair(inbox, pair, tag):
    """Atomically publish exactly two complete assignments to the checker lane."""
    inbox = Path(inbox)
    inbox.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=inbox, prefix=".publish-", suffix=".json",
                                     delete=False, encoding="ascii") as stream:
        json.dump(pair, stream)
        stream.flush()
        os.fsync(stream.fileno())
        temporary = Path(stream.name)
    target = inbox / f"{tag}.json"
    os.replace(temporary, target)
    return target


def full_record(folder):
    try:
        return json.loads((folder / "full-result.json").read_bytes())
    except (OSError, ValueError):
        return None


def model_candidate(record, published):
    model = (record or {}).get("model") or {}
    return not published and model.get("status") == "candidate" and bool(model.get("assignments"))


def lane_verified(folder):
    try:
        result = json.loads((folder / "checked" / "result.json").read_bytes())
    except (OSError, ValueError):
        return False
    return result.get("status") == "NONUNIQUE_VERIFIED"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", required=True)
    parser.add_argument("--entry", type=Path, required=True)
    parser.add_argument("--inbox", required=True)
    parser.add_argument("--deadline-monotonic", type=float, required=True)
    parser.add_argument("--lane-only", action="store_true",
                        help="Retry attempt after the full query OOM'd: keep only the candidate checker")
    args = parser.parse_args()
    require_containment()
    folder = args.entry.parent
    entry = json.loads(args.entry.read_bytes())
    common = ["--raw", args.raw, "--deadline-monotonic", str(args.deadline_monotonic)]
    commands = [
        ("checked", [str(HERE / "evidence_lane.py"), *common, "--raw-sha256", entry["raw_sha256"],
                     "--inbox", args.inbox, "--run", str(folder / "checked")]),
    ]
    if not args.lane_only:
        commands.append(
            ("full", [str(HERE / "full_decision.py"), *common, "--entry", str(args.entry),
                      "--out", str(folder / "full-result.json")]))
    processes = []
    published_model = False
    model_checked = False
    try:
        for name, command in commands:
            with (folder / (name + ".log")).open("xb") as log:
                processes.append(subprocess.Popen([sys.executable, *command], stdout=log, stderr=subprocess.STDOUT))
        while time.monotonic() < args.deadline_monotonic:
            record = full_record(folder)
            if record is not None:
                if not model_checked and model_candidate(record, published_model):
                    model_checked = True
                    pair = record["model"]["assignments"]
                    try:
                        with IndexedR1CS(Path(args.raw)) as circuit:
                            valid = pair_valid(circuit, read_header(args.raw), pair)
                    except (OSError, ValueError, RuntimeError) as exc:
                        valid = False
                        model_error = f"{type(exc).__name__}: {exc}"
                    else:
                        model_error = None
                    (folder / "model-check.json").write_text(json.dumps(dict(
                        status="candidate" if valid else "rejected", error=model_error),
                        indent=2), encoding="utf-8")
                    if valid:
                        tag = "full-model-" + str(record.get("query_sha256") or "model")[:16]
                        publish_pair(args.inbox, pair, tag)
                        published_model = True
            if lane_verified(folder):
                break
            if all(p.poll() is not None for p in processes):
                break
            time.sleep(0.1)
    finally:
        for p in processes:
            if p.poll() is None:
                p.terminate()
        for p in processes:
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())
