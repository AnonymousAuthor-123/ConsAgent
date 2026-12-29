"""Generate a positive proof from raw inputs and replay it with a second parser."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

RESEARCH = Path(__file__).resolve().parents[1]
LIBRARY = RESEARCH / "inference_rules"
sys.path.insert(0, str(LIBRARY))
from algebra import derive, read
from radix import derive_bounds
from replay import check
from independent_r1cs import P, read_r1cs
sys.path.insert(0,str(RESEARCH/"propagation"))
from propagate import make_proof
from check_steps import verify_steps
sys.path.insert(0,str(RESEARCH/"curve_extension"))
from curve_extension import available,check_curve


def verified(raw, digest, bundle):
    if not __debug__ or hashlib.sha256(raw.read_bytes()).hexdigest() != digest:
        raise ValueError("invalid verification configuration or raw circuit digest")
    spec = dict(id=raw.stem, sha256=digest)
    fresh=not bundle.exists()
    if not fresh:
        text = bundle.read_bytes()
        proof = json.loads(text)
    else:
        header, rows = read(raw)
        base = derive(spec, header, rows, {0, *header["inputs"]}, "inputs")
        bounds = derive_bounds(spec, "from-inputs", base, header, rows)
        proof = dict(algebra=base, bounds=bounds)
    if proof["algebra"]["seed"] != "inputs":
        raise ValueError("only declared inputs may seed a row certificate")
    report = check(spec, proof["algebra"], proof["bounds"], raw.parent, include_known=True)
    if fresh:
        if report["open_outputs"]:
            extra, _ = make_proof(header,rows,set(report["known_wires"]),proof["algebra"])
            proof["propagation"] = extra
    if "propagation" in proof:
        hdr,source_rows=read_r1cs(raw)
        known=verify_steps(source_rows,hdr[0],proof["algebra"],report["known_wires"],proof["propagation"],P)
        remaining=[w for w in range(1,hdr[1]+1) if w not in known]
        report.update(known_wires=sorted(known),open_outputs=remaining,proved_outputs=hdr[1]-len(remaining),
                      status="OPEN" if remaining else "UNIQUE",
                      propagation_steps=len(proof["propagation"]["trace"]),
                      signed_branch_joins=sum(e[0]=="join" for e in proof["propagation"]["trace"]))
    if (fresh and report["open_outputs"]) or "curve_extension" in proof:
        entry=available(digest)
        if entry is None and "curve_extension" in proof:
            raise ValueError("missing bound symbol map for curve certificate")
        if entry is not None:
            known,record=check_curve(raw,digest,proof,report,entry)
            if not fresh and record!=proof["curve_extension"]:
                raise ValueError("curve certificate replay mismatch")
            proof["curve_extension"]=record
            remaining=record["open_outputs"]
            report.update(known_wires=sorted(known),open_outputs=remaining,
                          proved_outputs=report["outputs"]-len(remaining),status="OPEN" if remaining else "UNIQUE",
                          curve_new_wires=record["new_wires"],curve_conditional=record["conditional"])
    if fresh:
        text=json.dumps(proof).encode()
        temp = bundle.with_suffix(".tmp")
        temp.write_bytes(text)
        temp.replace(bundle)
    report.update(certificate_sha256=hashlib.sha256(text).hexdigest(), certificate=str(bundle))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("raw", type=Path)
    parser.add_argument("digest")
    parser.add_argument("certificate", type=Path)
    args = parser.parse_args()
    print(json.dumps(verified(args.raw, args.digest, args.certificate)))
