"""Check determinacy certificates or a supplied pair of complete assignments."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from algebra import derive
from canonical_r1cs import read
from checker import verify
from radix import derive_bounds
from replay import check
from propagate import make_proof
from check_steps import verify_steps
from canonical_pack import prove
from independent_r1cs import P, read_r1cs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("circuit", type=Path)
    parser.add_argument("--pair", type=Path, help="JSON array containing two assignments")
    parser.add_argument("--out", type=Path, help="new directory for pair evidence")
    args = parser.parse_args()
    path = args.circuit
    if path.suffix != ".r1cs" or bool(args.pair) != bool(args.out):
        parser.error("use a .r1cs file and supply --pair and --out together")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if args.pair:
        result = verify(path, json.loads(args.pair.read_text()), digest, args.out)
    else:
        spec = {"id": path.stem, "sha256": digest}
        header, rows = read(path)
        proof = derive(spec, header, rows, {0, *header["inputs"]}, "inputs")
        ext = derive_bounds(spec, "from-inputs", proof, header, rows)
        result = check(spec, proof, ext, path.parent, include_known=True)
        known = set(result.pop("known_wires"))
        if result["open_outputs"]:
            for target in result["open_outputs"]:
                if target not in known:
                    known.update(prove(path, known, target)["proved_wires"])
            trace, proposed = make_proof(header, rows, known, proof)
            _, binary = read_r1cs(path)
            verified = verify_steps(binary, header["wires"], proof, known, trace, P)
            if verified != proposed:
                raise ValueError("inconsistent proof replay")
            remaining = sorted(set(header["outputs"]) - verified)
            result.update(open_outputs=remaining, proved_outputs=len(header["outputs"]) - len(remaining),
                          status="OPEN" if remaining else "UNIQUE")
    print(json.dumps(result, indent=2))
    if result["status"] == "REJECTED":
        sys.exit(1)


if __name__ == "__main__":
    main()
