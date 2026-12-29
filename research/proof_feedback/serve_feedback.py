"""Feed the deployed curve verifier's unconditional facts into generic propagation."""
from hashlib import sha256
import json
from pathlib import Path

import serve
from serve_reduced import DifferenceView
from row_certificate import P, make_proof, read, read_r1cs, verify_steps


class FeedbackWorker(serve.UniqueWorker):
    def replay_rows(self):
        if self.row_report is not None:
            return
        super().replay_rows()
        report = self.row_report
        if report["status"] != "OPEN" or not report.get("curve_new_wires"):
            return

        base_path = Path(report["certificate"])
        base_bytes = base_path.read_bytes()
        if sha256(base_bytes).hexdigest() != report["certificate_sha256"]:
            raise ValueError("base certificate changed")
        algebra = json.loads(base_bytes)["algebra"]
        identity = self.k.identity()
        raw = Path(identity["raw"])
        if sha256(raw.read_bytes()).hexdigest() != identity["raw_sha256"]:
            raise ValueError("raw circuit changed")
        hdr, independent_rows = read_r1cs(raw)
        binding = dict(raw_sha256=identity["raw_sha256"], base_sha256=report["certificate_sha256"])
        path = self.case / "feedback-certificate.json"

        def check(known, proof):
            checked = verify_steps(independent_rows, hdr[0], algebra, known, proof, P)
            if not known <= checked:
                raise ValueError("replay lost a previously established wire")
            return checked

        seed = set(self.row_known)
        if not path.exists():
            header, rows = read(raw)
            current = seed
            passes = []
            while True:
                proof, predicted = make_proof(header, rows, current, algebra)
                checked = check(current, proof)
                if predicted != checked:
                    raise ValueError("generated and replayed wire sets differ")
                passes.append(proof)
                if checked == current or set(header["outputs"]) <= checked:
                    break
                current = checked
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(binding=binding, passes=passes)))
            tmp.replace(path)

        stored = path.read_bytes()
        bundle = json.loads(stored)
        if bundle["binding"] != binding:
            raise ValueError("feedback certificate binding mismatch")
        known = seed
        gains = []
        for proof in bundle["passes"]:
            checked = check(known, proof)
            gains.append(len(checked - known))
            known = checked
        remaining = set(self.h["outputs"]) - known
        report.update(status="OPEN" if remaining else "UNIQUE", open_count=len(remaining),
                      proved_outputs=len(self.h["outputs"])-len(remaining))
        report["feedback"] = dict(new_wires=sorted(known-seed), gains_per_pass=gains,
                                  certificate=str(path), sha256=sha256(stored).hexdigest())
        self.row_known = known


if __name__ == "__main__":
    serve.EquationView = DifferenceView
    serve.UniqueWorker = FeedbackWorker
    serve.main()
