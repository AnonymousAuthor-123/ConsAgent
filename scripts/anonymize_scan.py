#!/usr/bin/env python3
"""Scan a candidate public directory for internal paths, credentials, or server identifiers.

Usage: python scripts/anonymize_scan.py <dir>
Exit code 0 when no HIGH findings, 1 otherwise.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SKIP_DIRS = {".git", "__pycache__", ".venv", "node_modules", ".uv-cache", ".claude"}
MAX_BYTES = 2_000_000

PATTERNS = [
    ("high", "internal home path", re.compile(r"/media/user/[A-Za-z0-9_.-]+")),
    ("high", "internal username", re.compile(r"\bpengyu\b", re.IGNORECASE)),
    ("high", "private subnet", re.compile(r"\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")),
    ("high", "windows user path", re.compile(r"[A-Za-z]:\\Users\\[^\\\s]+")),
    ("high", "credential value", re.compile(
        r"\b(?:api_key|secret_key|password)\b\s*[:=]\s*[\"']?[A-Za-z0-9_\-]{8,}", re.IGNORECASE)),
    ("high", "key-like token", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("medium", "internal credential default", re.compile(r"runtime/(deepseek_)?credentials\.json")),
    ("medium", "user config path", re.compile(r"\.config/zk_[A-Za-z0-9_]+\.json")),
    ("medium", "email-like", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("medium", "consagent unit name", re.compile(r"consagent-[a-z0-9]+-[0-9T]+Z")),
    ("low", "linux home path", re.compile(r"/home/[A-Za-z0-9_.-]+/")),
]


def scan(root: Path) -> int:
    findings: list[tuple[str, str, str, int, str]] = []
    file_count = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.resolve() == Path(__file__).resolve():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.stat().st_size > MAX_BYTES:
            continue
        data = path.read_bytes()
        if b"\x00" in data[:4096]:
            continue
        file_count += 1
        text = data.decode("utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            for severity, label, pattern in PATTERNS:
                hit = pattern.search(line)
                if hit:
                    snippet = line.strip()[:160]
                    findings.append((severity, label, str(path.relative_to(root)), lineno, snippet))
    print(f"scanned {file_count} text files under {root}")
    for severity, label, rel, lineno, snippet in findings:
        print(f"[{severity.upper()}] {label}: {rel}:{lineno}: {snippet}")
    high = sum(1 for f in findings if f[0] == "high")
    medium = sum(1 for f in findings if f[0] == "medium")
    print(f"summary: high={high} medium={medium} low={sum(1 for f in findings if f[0] == 'low')}")
    return 1 if high else 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    if not args.directory.is_dir():
        parser.error("not a directory")
    return scan(args.directory)


if __name__ == "__main__":
    sys.exit(main())
