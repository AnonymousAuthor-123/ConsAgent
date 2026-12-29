"""Collect the existing verifier's initial propagation and automatic proof pass."""
import concurrent.futures
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
RESEARCH = PROJECT / "research"
GUARD = RESEARCH / "resource_guard/bounded_run.py"
RAW = RESEARCH / "dataset/circom"


def save(file, obj):
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj))
    tmp.replace(file)


def case(spec):
    sys.path.insert(0, str(RESEARCH / "proof_worker"))
    from worker import Worker, certified_known, invalidate
    folder = HERE / "native" / spec["id"]
    raw = RAW / (spec["id"] + ".r1cs")
    assert hashlib.sha256(raw.read_bytes()).hexdigest() == spec["sha256"]
    start = time.monotonic()
    worker = Worker(folder / "run", raw)
    try:
        for stage in ("initial", "advanced"):
            automatic = []
            if stage == "advanced":
                automatic = worker.workflow.advance()["automatic"]
            snap = worker.k.snapshot()
            known = sorted(certified_known(snap))
            save(folder / (stage + ".json"), dict(id=spec["id"], sha256=spec["sha256"], known=known,
                 outputs=worker.h["outputs"], status=snap["status"], automatic=automatic,
                 seconds=round(time.monotonic()-start,3)))
    finally:
        invalidate(folder / "run/private")


def launch(spec):
    folder = HERE / "native" / spec["id"]
    folder.mkdir(parents=True, exist_ok=False)
    with (folder / "log").open("w") as f:
        run = subprocess.run([sys.executable,str(GUARD),"--seconds","150","--memory",str(8*1024**3),
            "--receipt",str(folder / "guard.json"),"--",sys.executable,str(Path(__file__).resolve()),
            spec["id"]],stdout=f,stderr=subprocess.STDOUT)
    return spec["id"], run.returncode


if __name__ == "__main__":
    cases = json.loads((HERE / "selection.json").read_text())["selected"]
    if len(sys.argv) == 2:
        case(next(c for c in cases if c["id"] == sys.argv[1]))
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            print(list(pool.map(launch, cases)), flush=True)
