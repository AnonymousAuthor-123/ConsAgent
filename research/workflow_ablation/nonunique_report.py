"""Persist an analyst NONUNIQUE hypothesis without terminating UNIQUE.

A report is a lead for the independent counterexample lane.  It is never
evidence and never changes the UNIQUE obligation set.
"""
import hashlib
import json
from pathlib import Path


def validate(case, raw_sha256, arguments, declared_outputs=None):
    if not isinstance(arguments, dict):
        raise ValueError("report must be an object")
    reason = arguments.get("reason")
    rows = arguments.get("rows", [])
    outputs = arguments.get("affected_outputs", [])
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("report_nonunique requires a nonempty reason")
    if (not isinstance(rows, list) or len(rows) > 64
            or any(type(value) is not int or value < 0 for value in rows)):
        raise ValueError("rows must be a list of up to 64 nonnegative row ids")
    if (not isinstance(outputs, list) or len(outputs) > 64
            or any(type(value) is not int or value <= 0 for value in outputs)):
        raise ValueError("affected_outputs must be a list of positive wire ids")
    if declared_outputs is not None and any(value not in declared_outputs for value in outputs):
        raise ValueError("affected_outputs contains a non-output wire")
    return dict(case=case, raw_sha256=raw_sha256, reason=reason.strip()[:8000],
                rows=sorted(set(rows)), affected_outputs=sorted(set(outputs)),
                source="model_report")


def save(folder, record):
    """Write an immutable report and replace the latest pointer atomically."""
    folder = Path(folder)
    reports = folder / "nonunique-reports"
    reports.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()[:16]
    path = reports / (digest + ".json")
    if not path.exists():
        path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    latest = folder / "nonunique-report-latest.json"
    temporary = latest.with_suffix(".tmp")
    temporary.write_text(json.dumps(dict(record, report_id=digest, report_path=str(path)),
                                    indent=2), encoding="utf-8")
    temporary.replace(latest)
    return dict(report_id=digest, report_path=str(path), latest=str(latest))


def latest(folder):
    try:
        return json.loads((Path(folder) / "nonunique-report-latest.json").read_text())
    except (OSError, ValueError):
        return None
