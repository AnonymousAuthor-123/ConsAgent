#!/usr/bin/env python3
"""Generate SHA256SUMS for a release directory.

Usage: python scripts/make_manifest.py <dir> [--json <path>]
Writes <dir>/SHA256SUMS (sorted "sha  relpath" lines) and optionally a JSON map.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

SKIP_DIRS = {".git", "__pycache__", ".venv", "node_modules", ".uv-cache", ".claude"}
SKIP_NAMES = {"SHA256SUMS", "MANIFEST.json"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args()
    root = args.directory.resolve()
    if not root.is_dir():
        parser.error("not a directory")
    entries = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts) or path.name in SKIP_NAMES:
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        entries.append((digest, rel.as_posix()))
    lines = [f"{digest}  {rel}" for digest, rel in sorted(entries, key=lambda item: item[1])]
    (root / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if args.json is not None:
        args.json.write_text(json.dumps({rel: digest for digest, rel in entries}, indent=2, sort_keys=True) + "\n",
                            encoding="utf-8")
    print(f"wrote {root / 'SHA256SUMS'} with {len(lines)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
