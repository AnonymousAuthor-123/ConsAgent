"""Verify complete pairs atomically published as <case-inbox>/<unique-name>.json.

The file contains the legacy checker's two-element JSON array. A publisher
writes a temporary file and renames it into the inbox after closing it.
The parent reads only this lane's atomically published top-level result.json.
"""
import argparse
import errno
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import stat
import sys
import tempfile
import time


RESEARCH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RESEARCH / "resource_guard"))
sys.path.insert(0, str(RESEARCH / "counterexample_checker"))
from bounded_run import require_containment
from checker import verify


class LaneCancelled(Exception):
    pass


class DeadlineReached(Exception):
    pass


def save(path, record):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(record, ensure_ascii=True), encoding="utf-8")
    temp.replace(path)


def read_pair(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ELOOP):
            raise ValueError("candidate disappeared or became a symlink") from exc
        raise
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("candidate must be a regular file")
        pair = json.load(stream)
    if not isinstance(pair, list) or len(pair) != 2 or any(not isinstance(w, list) for w in pair):
        raise ValueError("expected a JSON array containing two assignment arrays")
    return pair


def pair_key(pair):
    # Ignore JSON whitespace and bound serialization overhead for long vectors.
    digest = hashlib.sha256()
    for vector in pair:
        digest.update(b"[")
        for offset in range(0, len(vector), 8192):
            chunk = json.dumps(vector[offset:offset + 8192], separators=(",", ":"))
            digest.update(chunk.encode("ascii"))
        digest.update(b"]")
    return digest.hexdigest()


def check_candidate(raw, expected, inbox_file, run, prior):
    try:
        pair = read_pair(inbox_file)
        key = pair_key(pair)
    except (ValueError, RecursionError) as exc:
        return dict(status="REJECTED", reason=str(exc))
    if key in prior:
        return dict(status="DUPLICATE", pair_sha256=key, original_submission=prior[key])
    prior[key] = inbox_file.name
    # The legacy checker copies the raw file into every bundle. Keep the
    # accepted bundle and the rejection receipts without duplicating the
    # circuit on disk for each rejected submission.
    with tempfile.TemporaryDirectory(dir=run) as staging:
        bundle_dir = Path(staging) / "bundle"
        proof = verify(raw, pair, expected, bundle_dir)
        if proof["raw_sha256"] != expected:
            raise RuntimeError("legacy checker saw a different original circuit")
        if proof["status"] == "REJECTED":
            return dict(status="REJECTED", pair_sha256=key, reason=proof["reason"])
        if proof["status"] != "NONUNIQUE_VERIFIED":
            raise RuntimeError("unexpected legacy checker status")
        final_bundle = run / "certificate"
        bundle_dir.rename(final_bundle)
        return dict(status="NONUNIQUE_VERIFIED", pair_sha256=key,
                    evidence=dict(bundle=str(final_bundle / "bundle.json"),
                                  sha256=proof["evidence"]["sha256"]))


def watch(raw, expected, inbox, run, deadline):
    inbox.mkdir(parents=True, exist_ok=True)
    receipts = run / "submissions"
    receipts.mkdir()
    seen_names = set()
    prior = {}
    while time.monotonic() < deadline:
        with os.scandir(inbox) as entries:
            for entry in entries:
                if (not entry.name.endswith(".json") or entry.name in seen_names
                        or not entry.is_file(follow_symlinks=False)):
                    continue
                record = check_candidate(raw, expected, Path(entry.path), run, prior)
                finished = time.monotonic()
                if finished >= deadline:
                    raise DeadlineReached
                seen_names.add(entry.name)
                receipt = receipts / f"{len(seen_names):06d}.json"
                record.update(submission=entry.name, raw_sha256=expected, finished_monotonic=finished)
                save(receipt, record)
                if record["status"] == "NONUNIQUE_VERIFIED":
                    return dict(**record, stop_reason="verified_complete_pair",
                                submission_receipt=str(receipt))
        delay = deadline - time.monotonic()
        if delay > 0:
            time.sleep(min(1.0, delay))
    raise DeadlineReached


def interrupt(signum, frame):
    if signum == signal.SIGALRM:
        raise DeadlineReached
    raise LaneCancelled


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--raw-sha256", required=True)
    parser.add_argument("--inbox", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--deadline-monotonic", type=float, required=True)
    args = parser.parse_args()
    if not re.fullmatch("[0-9a-f]{64}", args.raw_sha256) or not math.isfinite(args.deadline_monotonic):
        parser.error("a lowercase SHA-256 and a finite monotonic deadline are required")
    require_containment()
    run = args.run.resolve()
    inbox = args.inbox.resolve()
    if run == inbox:
        parser.error("evidence output and candidate inbox must be different directories")
    run.mkdir(parents=True, exist_ok=False)
    try:
        signal.signal(signal.SIGTERM, interrupt)
        signal.signal(signal.SIGINT, interrupt)
        signal.signal(signal.SIGALRM, interrupt)
        remaining = args.deadline_monotonic - time.monotonic()
        if remaining <= 0:
            raise DeadlineReached
        signal.setitimer(signal.ITIMER_REAL, remaining)
        result = watch(args.raw.resolve(), args.raw_sha256, inbox, run, args.deadline_monotonic)
    except DeadlineReached:
        result = dict(status="UNKNOWN", stop_reason="TIMEOUT")
    except LaneCancelled:
        result = dict(status="UNKNOWN", stop_reason="CANCELLED")
    except Exception as exc:
        result = dict(status="ERROR", stop_reason="VERIFICATION_ERROR", error=f"{type(exc).__name__}: {exc}")
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    result["raw_sha256"] = args.raw_sha256
    save(run / "result.json", result)
    return int(result["status"] == "ERROR")


if __name__ == "__main__":
    sys.exit(main())
