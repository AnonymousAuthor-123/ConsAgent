"""Refund 429 wait time from the case's effective wall-clock budget."""
import fcntl
import json
import os
import pathlib
import time


def enabled():
    return os.environ.get("AGENT_REFUND_429") == "1"


def _path():
    return pathlib.Path(os.environ.get("AGENT_SKEW_FILE", "/tmp/qwen-skew.json"))


def skew():
    if not enabled():
        return 0.0
    try:
        return float(json.loads(_path().read_text()).get("skew", 0.0))
    except (OSError, ValueError, TypeError):
        return 0.0


def add(seconds):
    if not enabled() or seconds <= 0:
        return
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_suffix(path.suffix + ".lock")
    with lock.open("a") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            data = {}
        data["skew"] = float(data.get("skew", 0.0)) + float(seconds)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(path)
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def now():
    return time.monotonic() - skew()


def remaining(deadline):
    return deadline - now()
