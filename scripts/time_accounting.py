#!/usr/bin/env python3
"""Summarize per-case wall-clock timing records.

Inputs:
  * a CSV with a `wall_seconds` column (e.g. supplement/timing_rq1_unique_branch.csv), or
  * a directory tree of JSON result files containing `wall_seconds` (or `seconds`).

Output: count, median, p90 and max wall seconds grouped by status and stop_reason.

Time accounting notes (see docs/TIMING.md):
  * the nominal per-case budget in the reported experiments is 1800 s;
  * inconclusive outcomes (timeouts, resource failures, other errors) remain in the
    evaluation denominator; retries are part of the recorded runs;
  * `wall_seconds` is the measured end-to-end case wall time; it is not normalized
    by CPU count or concurrency.
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
from collections import defaultdict
from pathlib import Path


def pct(values, q):
    if not values:
        return float("nan")
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return ordered[index]


def summarize(records):
    groups = defaultdict(list)
    for rec in records:
        key = (rec.get("status") or "NA", rec.get("stop_reason") or "NA")
        groups[key].append(float(rec["wall_seconds"]))
    print("status\tstop_reason\tn\tmedian_s\tp90_s\tmax_s")
    for (status, reason), vals in sorted(groups.items()):
        print(f"{status}\t{reason}\t{len(vals)}\t{statistics.median(vals):.1f}\t{pct(vals, 0.9):.1f}\t{max(vals):.1f}")
    all_vals = [v for vals in groups.values() for v in vals]
    if all_vals:
        print(f"ALL\t-\t{len(all_vals)}\t{statistics.median(all_vals):.1f}\t{pct(all_vals, 0.9):.1f}\t{max(all_vals):.1f}")


def from_csv(path: Path):
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    records = []
    for row in rows:
        if row.get("wall_seconds") in (None, "", "NA"):
            continue
        records.append(dict(status=row.get("status"), stop_reason=row.get("stop_reason"),
                            wall_seconds=float(row["wall_seconds"])))
    return records


def from_tree(root: Path):
    records = []
    for path in sorted(root.rglob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        value = data.get("wall_seconds", data.get("seconds"))
        if isinstance(value, (int, float)):
            records.append(dict(status=data.get("status") or "NA", stop_reason=data.get("stop_reason") or "NA",
                                wall_seconds=float(value), file=str(path)))
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="CSV file or directory of JSON result files")
    args = parser.parse_args()
    records = from_csv(args.path) if args.path.is_file() else from_tree(args.path)
    if not records:
        print("no wall_seconds records found")
        return 1
    summarize(records)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
