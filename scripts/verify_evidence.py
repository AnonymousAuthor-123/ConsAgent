#!/usr/bin/env python3
"""Independent verification CLI for ConsAgent evidence.

Two certificate kinds are supported:

  nv      NONUNIQUE_VERIFIED pair: two complete witnesses over the original R1CS,
          checked by two independent readers (canonical_r1cs, independent_r1cs).
  unique  UNIQUE row certificate: replay a row-certificate.json with the bundled
          row_certificate verifier (independent binary reader + proof replay).

The verifier is deliberately standalone: it never calls a solver or an API.
Exit status is 0 only when the evidence verifies.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LIB = ROOT / "research"
NV_DIR = LIB / "nonunique_closure_v1"
UNIQUE_DIR = LIB / "unique_context_v1"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_nv_libs():
    sys.path.insert(0, str(NV_DIR))
    import canonical_r1cs
    import independent_r1cs
    return canonical_r1cs, independent_r1cs


def _load_unique_lib():
    sys.path.insert(0, str(UNIQUE_DIR))
    import row_certificate
    return row_certificate


def verify_nv(bundle_dir: Path, raw_override: Path | None = None) -> dict:
    canonical_r1cs, independent_r1cs = _load_nv_libs()
    P = canonical_r1cs.P
    files = json.loads((bundle_dir / "bundle.json").read_text(encoding="utf-8"))
    if not isinstance(files, dict) or "witnesses.json" not in files or "result.json" not in files:
        raise ValueError("bundle.json must bind witnesses.json and result.json")

    raw = raw_override if raw_override is not None else bundle_dir / "circuit.r1cs"
    if not raw.is_file():
        raise ValueError("circuit.r1cs missing; pass --raw <path>")
    digest = sha256_file(raw)
    if "circuit.r1cs" in files and digest != files["circuit.r1cs"]:
        raise ValueError("raw binding mismatch against bundle.json")
    for name, expected in files.items():
        if name == "circuit.r1cs":
            continue
        candidate = bundle_dir / name
        if not candidate.is_file() or sha256_file(candidate) != expected:
            raise ValueError(f"evidence integrity failure: {name}")

    result = json.loads((bundle_dir / "result.json").read_text(encoding="utf-8"))
    if result.get("raw_sha256") != digest:
        raise ValueError("result.json raw_sha256 does not match circuit")
    pair = json.loads((bundle_dir / "witnesses.json").read_text(encoding="utf-8"))

    primary, ws = canonical_r1cs.check_pair(raw, *pair)
    boundary, rows = independent_r1cs.read_r1cs(raw)
    nw, no, npub, npriv = boundary
    for witness in ws:
        if len(witness) != nw or witness[0] != 1:
            raise ValueError("independent witness boundary mismatch")
        for index, row in enumerate(rows):
            values = [sum(int(coef) * witness[wire] for wire, coef in lc.items()) % P for lc in row]
            if (values[0] * values[1] - values[2]) % P:
                raise ValueError(f"independent row violation {index}")
    inputs = list(range(1 + no, 1 + no + npub + npriv))
    outputs = list(range(1, 1 + no))
    if any(ws[0][i] != ws[1][i] for i in inputs):
        raise ValueError("independent input mismatch")
    changed = [i for i in outputs if ws[0][i] != ws[1][i]]
    if not changed:
        raise ValueError("independent outputs identical")

    return {
        "kind": "NONUNIQUE_VERIFIED",
        "raw_sha256": digest,
        "verified": True,
        "rows_per_witness": len(rows),
        "same_inputs": inputs,
        "different_outputs": changed,
        "primary": primary,
        "checker_hashes": {
            name: sha256_file(NV_DIR / name)
            for name in ("canonical_r1cs.py", "independent_r1cs.py")
        },
    }


def verify_unique(raw: Path, digest: str, certificate: Path) -> dict:
    row_certificate = _load_unique_lib()
    if sha256_file(raw) != digest:
        raise ValueError("raw circuit digest mismatch")
    report = row_certificate.verified(raw, digest, certificate)
    ok = report.get("status") == "UNIQUE" and not report.get("open_outputs")
    report = dict(report)
    report["kind"] = "UNIQUE"
    report["verified"] = bool(ok)
    return report


def selftest() -> int:
    canonical_r1cs, _ = _load_nv_libs()
    P = canonical_r1cs.P
    with tempfile.TemporaryDirectory(prefix="consagent-verify-") as tmp:
        folder = Path(tmp)
        raw = folder / "circuit.r1cs"
        canonical_r1cs.write_control(raw, outputs=2, ambiguous=True)
        pair = [[1, 0, 1, 0], [1, 1, 0, 0]]
        (folder / "witnesses.json").write_text(json.dumps(pair), encoding="utf-8")
        result = {"status": "NONUNIQUE_VERIFIED", "raw_sha256": sha256_file(raw)}
        (folder / "result.json").write_text(json.dumps(result), encoding="utf-8")
        bundle = {
            "witnesses.json": sha256_file(folder / "witnesses.json"),
            "result.json": sha256_file(folder / "result.json"),
            "circuit.r1cs": sha256_file(raw),
        }
        (folder / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
        report = verify_nv(folder)
        assert report["verified"] and report["rows_per_witness"] == 2
        # A corrupted witness must be rejected.
        bad = folder / "bad"
        bad.mkdir()
        for name in ("circuit.r1cs", "result.json"):
            (bad / name).write_bytes((folder / name).read_bytes())
        (bad / "witnesses.json").write_text(json.dumps([[1, 0, 1, 0], [1, 0, 1, 0]]), encoding="utf-8")
        (bad / "bundle.json").write_text(json.dumps({
            "witnesses.json": sha256_file(bad / "witnesses.json"),
            "result.json": sha256_file(bad / "result.json"),
            "circuit.r1cs": sha256_file(bad / "circuit.r1cs"),
        }), encoding="utf-8")
        try:
            verify_nv(bad)
            raise AssertionError("corrupted pair was accepted")
        except ValueError:
            pass
    print(json.dumps({"selftest": "ok"}))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p_nv = sub.add_parser("nv", help="verify a NONUNIQUE_VERIFIED bundle directory")
    p_nv.add_argument("bundle", type=Path, help="directory with bundle.json/witnesses.json/result.json")
    p_nv.add_argument("--raw", type=Path, default=None, help="original circuit R1CS (if not in bundle dir)")
    p_u = sub.add_parser("unique", help="verify a UNIQUE row-certificate.json")
    p_u.add_argument("raw", type=Path)
    p_u.add_argument("digest", help="sha256 of the raw R1CS")
    p_u.add_argument("certificate", type=Path)
    sub.add_parser("selftest", help="run the synthetic NV self-test")
    args = parser.parse_args()
    try:
        if args.command == "selftest":
            return selftest()
        if args.command == "nv":
            report = verify_nv(args.bundle, args.raw)
        else:
            report = verify_unique(args.raw, args.digest, args.certificate)
    except Exception as exc:  # noqa: BLE001 - CLI reports rejection
        print(json.dumps({"verified": False, "error": f"{type(exc).__name__}: {exc}"}))
        return 1
    print(json.dumps(report, indent=2))
    return 0 if report.get("verified") else 1


if __name__ == "__main__":
    sys.exit(main())
