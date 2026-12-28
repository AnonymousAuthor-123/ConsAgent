"""Verify an existing corpus against the published manifest."""
import csv
import hashlib
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("Usage: python3 datasets/check.py CORPUS")
root = Path(sys.argv[1])
seen = set()
with Path(__file__).with_name("manifest.csv").open() as stream:
    for row in csv.DictReader(stream):
        expected = row["r1cs_sha256"]
        path = root / row["frontend"] / (expected + ".r1cs")
        digest = hashlib.sha256()
        with path.open("rb") as fp:
            for block in iter(lambda: fp.read(1048576), b""):
                digest.update(block)
        if digest.hexdigest() != expected or expected in seen:
            raise SystemExit(f"Mismatch or duplicate: {path}")
        seen.add(expected)
if len(seen) != 1732:
    raise SystemExit("Unexpected dataset size")
print(f"Verified {len(seen)} distinct circuits.")
