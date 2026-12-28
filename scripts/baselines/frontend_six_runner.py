"""Run Picus, ConsCS and flat CIVER over the frozen six-frontend matrices."""
import hashlib
import json
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import time
from collections import Counter

BASE = pathlib.Path(os.environ.get('CONSAGENT_ROOT', str(pathlib.Path(__file__).resolve().parents[2])))
OLD = BASE / "research/external_baselines87_v1"
PY = BASE / "venv/bin/python"
GUARD = BASE / "research/github_circom_top200_v1/baseline_guard.py"
MANIFEST = BASE / "research/frontend-six-instances-Wbrzp8/aligned-frame/six-hashes.jsonl"
MANIFEST_SHA = "d31e486259a8481abd7f4c2ea98d2da9d327742643d79ad8185e7c403d55a3dd"
CIVER = BASE / "research/civer-flat-pilot-eJRrFP5n/build/civer-flat"
CIVER_SHA = "10891c0f0f489edd10384a29ea5e62f2690d7d3c1723856bc88716dbafc5a6f0"
RACKET = BASE / "tools/racket-root"
GIB = 1024 ** 3
MEMORY = 8 * GIB
WALL = 1800
JOBS = 40
TOOLS = ("picus", "conscs", "civer_flat")
STATUSES = {"UNIQUE", "NOT_PROVED", "UNKNOWN", "TOO_BIG"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 ** 2), b""):
            h.update(chunk)
    return h.hexdigest()


def write(path, value):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    tmp.replace(path)


def dimensions(path):
    with open(path, "rb") as f:
        magic, version, sections = struct.unpack("<4sII", f.read(12))
        if (magic, version) != (b"r1cs", 1):
            raise ValueError("unsupported R1CS")
        for _ in range(sections):
            kind, length = struct.unpack("<IQ", f.read(12))
            if kind != 1:
                f.seek(length, 1)
                continue
            if length != 64 or struct.unpack("<I", f.read(4))[0] != 32:
                raise ValueError("unexpected header")
            f.read(32)
            wires, outputs, public, private, _, rows = struct.unpack("<IIIIQI", f.read(28))
            return dict(wires=wires, outputs=outputs, public_inputs=public,
                        private_inputs=private, rows=rows)
    raise ValueError("missing header")


def load_jobs():
    if sha256(MANIFEST) != MANIFEST_SHA:
        raise ValueError("manifest digest mismatch")
    if sha256(CIVER) != CIVER_SHA:
        raise ValueError("civer binary digest mismatch")
    jobs, seen = [], set()
    for line in MANIFEST.open():
        record = json.loads(line)
        digest = record["sha256"]
        if digest in seen:
            raise ValueError("duplicate matrix")
        seen.add(digest)
        front = record["frontends"][0]
        source = record["sources"][record["representative_source_index"][front]]
        matrix = pathlib.Path(source["matrix"])
        if not matrix.is_file() or sha256(matrix) != digest:
            raise ValueError("matrix digest mismatch: " + str(matrix))
        dims = dimensions(matrix)
        for tool in TOOLS:
            jobs.append(dict(sha256=digest, tool=tool, matrix=str(matrix), frontend=front, dims=dims))
    if len(seen) != 995 or len(jobs) != 2985:
        raise ValueError("unexpected job count")
    return jobs


def command(tool, matrix, d):
    env = os.environ.copy()
    env.update(PYTHONUNBUFFERED="1", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               MKL_NUM_THREADS="1")
    env["TMPDIR"] = str(d / "tmp")
    # systemd units inherit the manager environment, not this process's env,
    # so pass the tool-specific variables through /usr/bin/env explicitly.
    prefix = ["/usr/bin/env"]
    if tool == "picus":
        prefix += ["PLTCOLLECTS=" + str(RACKET / "usr/share/racket/collects"),
                   "PLTCONFIGDIR=" + str(RACKET / "etc/racket"),
                   "TMPDIR=" + str(d / "tmp")]
        return env, prefix + [str(RACKET / "usr/bin/racket"), "-G", str(RACKET / "etc/racket"),
                              "picus.rkt", "--solver", "cvc5", "--timeout", "5000",
                              "--json", str(d / "tool.json"), str(matrix)]
    prefix += ["PYTHONUNBUFFERED=1", "OMP_NUM_THREADS=1", "OPENBLAS_NUM_THREADS=1",
               "MKL_NUM_THREADS=1"]
    if tool == "conscs":
        return env, prefix + [str(PY), "analyze_circuit.py", str(matrix), str(d / "tool.log"),
                              str(d / "contributions.log"), "111", "4"]
    return env, prefix + [str(CIVER), str(matrix), "5000"]


def classify(tool, code, d, receipt):
    reason = (receipt.get("properties") or {}).get("Result")
    if reason == "timeout":
        return "timeout", None
    if reason == "oom-kill":
        return "oom", None
    native = receipt.get("exit_code", code)
    if tool == "picus":
        return {8: "unique", 9: "nonunique", 0: "unknown"}.get(native, "error"), None
    if tool == "conscs":
        log = d / "tool.log"
        if native == 0 and log.exists():
            import re
            match = re.findall(r"\*\* result:[ \t]*(.*)", log.read_text(errors="replace"))
            if match:
                raw = match[-1].strip()
                return {"CONSTRAINED!": "unique", "UNDER-CONSTRAINED!": "nonunique",
                        "NOT SURE": "unknown", "TIMEOUT": "timeout"}.get(raw, "error"), raw
        return "error", None
    out = (d / "stdout.log").read_text(errors="replace").splitlines() if (d / "stdout.log").exists() else []
    verdict = next((line.strip() for line in reversed(out) if line.strip() in STATUSES), "")
    if native != 0 or not verdict:
        return ("crash" if native < 0 or native == 101 else "error"), verdict or None
    return {"UNIQUE": "unique", "NOT_PROVED": "not_proved",
            "UNKNOWN": "unknown", "TOO_BIG": "too_big"}[verdict], verdict


RUN_TAG = "x"


def launch(job, d):
    matrix = d / "matrix.r1cs"
    if not matrix.exists():
        try:
            os.link(job["matrix"], matrix)
        except OSError:
            shutil.copyfile(job["matrix"], matrix)
    if sha256(matrix) != job["sha256"]:
        raise ValueError("task matrix digest mismatch")
    tmp_target = pathlib.Path("/tmp") / ("fesix-%s-%s" % (job["sha256"][:12], job["tool"]))
    if tmp_target.exists():
        shutil.rmtree(tmp_target, ignore_errors=True)
    tmp_target.mkdir(parents=True)
    tmp_link = d / "tmp"
    if tmp_link.is_symlink() or tmp_link.exists():
        if tmp_link.is_symlink():
            tmp_link.unlink()
        else:
            shutil.rmtree(tmp_link, ignore_errors=True)
    os.symlink(tmp_target, tmp_link)
    env, cmd = command(job["tool"], matrix, d)
    cwd = OLD / "ConsCS" if job["tool"] == "conscs" else (OLD / "Picus" if job["tool"] == "picus" else d)
    unit = "zkconstraint-fesix-%s-%s-%s" % (RUN_TAG, job["sha256"][:12], job["tool"])
    subprocess.run(["systemctl", "--user", "reset-failed", unit + ".service"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    argv = [str(PY), str(GUARD), "--seconds", str(WALL), "--memory", str(MEMORY),
            "--unit", unit, "--receipt", str(d / "containment.json"), "--"] + cmd
    log = (d / "stdout.log").open("w")
    proc = subprocess.Popen(argv, cwd=str(cwd), env=env, stdout=log, stderr=subprocess.STDOUT)
    return dict(proc=proc, log=log, job=job, dir=d, unit=unit, started=time.monotonic(),
                tmp_target=tmp_target)


def finish(entry):
    entry["log"].close()
    d, job = entry["dir"], entry["job"]
    tmp_target = entry.get("tmp_target")
    if tmp_target is not None:
        shutil.rmtree(tmp_target, ignore_errors=True)
    link = d / "tmp"
    if link.is_symlink():
        link.unlink()
    receipt = {}
    if (d / "containment.json").exists():
        try:
            receipt = json.loads((d / "containment.json").read_text())
        except ValueError:
            receipt = {}
    status, reported = classify(job["tool"], entry["proc"].returncode, d, receipt)
    record = dict(sha256=job["sha256"], tool=job["tool"], frontend=job["frontend"],
                  status=status, reported=reported, exit=entry["proc"].returncode,
                  seconds=round(time.monotonic() - entry["started"], 3),
                  memory_limit=MEMORY, wall_limit=WALL,
                  memory_peak=receipt.get("observed_memory_peak_bytes"),
                  systemd_result=(receipt.get("properties") or {}).get("Result"),
                  dims=job["dims"], unit=entry["unit"])
    write(d / "result.json", record)
    return record


def main():
    global RUN_TAG
    out = pathlib.Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    RUN_TAG = "".join(ch for ch in out.name[-14:] if ch.isalnum())
    jobs = load_jobs()
    results, pending = [], []
    for job in jobs:
        result = out / "tasks" / job["sha256"] / job["tool"] / "result.json"
        if result.exists():
            try:
                results.append(json.loads(result.read_text()))
                continue
            except ValueError:
                pass
        pending.append(job)
    (out / "manifest.json").write_text(json.dumps(
        dict(manifest=str(MANIFEST), manifest_sha256=MANIFEST_SHA,
             civer_sha256=CIVER_SHA, matrices=995, tasks=len(jobs),
             tools=list(TOOLS), memory_bytes=MEMORY, wall_seconds=WALL),
        indent=2) + "\n")
    running = {}
    while pending or running:
        while pending and len(running) < JOBS:
            job = pending.pop(0)
            d = out / "tasks" / job["sha256"] / job["tool"]
            d.mkdir(parents=True, exist_ok=True)
            try:
                running[job["sha256"] + "-" + job["tool"]] = launch(job, d)
            except Exception as exc:
                write(d / "result.json", dict(sha256=job["sha256"], tool=job["tool"],
                                             status="runner_error", error=repr(exc)))
                results.append(json.loads((d / "result.json").read_text()))
        for key, entry in list(running.items()):
            if entry["proc"].poll() is None:
                continue
            record = finish(entry)
            results.append(record)
            del running[key]
            write(out / "progress.json", dict(total=len(jobs), completed=len(results),
                                             running=len(running),
                                             counts=dict(Counter(r["status"] for r in results))))
            print(json.dumps(record), flush=True)
        if not running and pending:
            time.sleep(0.5)
        else:
            time.sleep(0.2)
    write(out / "complete.json", dict(total=len(jobs), completed=len(results),
                                      counts=dict(Counter(r["status"] for r in results)),
                                      results=results))


if __name__ == "__main__":
    main()
