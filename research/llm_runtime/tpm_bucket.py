"""Cross-process token-per-minute bucket for OpenAI-compatible providers."""
import fcntl
import json
import os
import pathlib
import time


def estimate(messages, max_tokens):
    chars = len(json.dumps(messages, ensure_ascii=False))
    return max(1, chars // 3 + int(max_tokens or 0) // 2)


def wait(tokens):
    limit = int(os.environ.get("AGENT_TPM_LIMIT", "0") or 0)
    if limit <= 0 or tokens <= 0:
        return
    path = pathlib.Path(os.environ.get("AGENT_TPM_STATE", "/tmp/agent-tpm.json"))
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_suffix(path.suffix + ".lock")
    while True:
        with lock.open("a") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            now = time.time()
            try:
                rows = json.loads(path.read_text())
            except (OSError, ValueError):
                rows = []
            rows = [row for row in rows if now - row[0] < 60 and row[1] > 0]
            used = sum(row[1] for row in rows)
            if used + tokens <= limit:
                rows.append([now, tokens])
                tmp = path.with_suffix(path.suffix + ".tmp")
                tmp.write_text(json.dumps(rows))
                tmp.replace(path)
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                return
            need = used + tokens - limit
            accumulated = 0
            delay = 1.0
            for stamp, value in rows:
                accumulated += value
                if accumulated >= need:
                    delay = max(0.5, stamp + 60 - now)
                    break
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        time.sleep(min(delay, 5.0))
