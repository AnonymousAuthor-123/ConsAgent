"""Start the existing line-based worker in a service owned by a single portfolio attempt."""
import queue
import subprocess
import sys
import threading
from pathlib import Path

from remote import ROOT, Remote


class PortfolioRemote(Remote):
    def __init__(self, case, raw, seconds, local, *, memory_bytes, worker_path, worker_unit):
        folder = Path(case)
        folder.mkdir(parents=True, exist_ok=True)
        root = Path(ROOT)
        command = [
            sys.executable, str(root / "research/resource_guard/bounded_run.py"),
            "--seconds", str(seconds), "--memory", str(memory_bytes), "--unit", worker_unit,
            "--receipt", str(folder / ("containment-" + worker_unit + ".json")),
            "--", str(root / "venv/bin/python"), worker_path, "--case", case, "--raw", raw,
        ]
        self.q = queue.Queue()
        self.stderr = (local / "ssh.log").open("a")
        try:
            self.p = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=self.stderr, text=True, encoding="utf-8")
        except OSError:
            self.stderr.close()
            raise

        def read():
            try:
                with self.p.stdout as stream:
                    for line in stream:
                        self.q.put(line)
            finally:
                self.q.put(None)

        threading.Thread(target=read, daemon=True).start()
