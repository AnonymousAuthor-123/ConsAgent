"""Unique-only worker adapter for the existing Flash controller."""
import argparse
import contextlib
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from residual import EquationView

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"proof_worker"))
from worker import Worker, certified_known, invalidate


class UniqueWorker(Worker):
    row_report = None
    row_known = frozenset()

    def replay_rows(self):
        if self.row_report is not None:
            return
        identity = self.k.identity()
        proof = self.case / "row-certificate.json"
        script = Path(__file__).with_name("row_certificate.py")
        seconds = max(0.1, min(90, self.k.snapshot()["remaining_seconds"] / 4))
        try:
            proc = subprocess.run(
                [sys.executable, str(script), str(identity["raw"]), identity["raw_sha256"], str(proof)],
                capture_output=True, text=True, check=True, timeout=seconds)
        except subprocess.TimeoutExpired:
            self.row_report = dict(status="TIMEOUT", budget_seconds=seconds)
            return
        report = json.loads(proc.stdout)
        self.row_known = set(report.pop("known_wires"))
        report["open_count"] = len(report.pop("open_outputs"))
        self.row_report = report

    def known(self, snapshot):
        return certified_known(snapshot) | self.row_known

    def context(self,target,known):
        if not hasattr(self,"equations"):
            self.equations=EquationView(self.h,self.rows)
        key=(target,frozenset(known))
        if getattr(self,"context_key",None)!=key:
            self.context_value=self.equations.build(target,known)
            self.context_key=key
        return self.context_value

    def compact(self,s=None):
        s=s or self.k.snapshot()
        state=super().compact(s)
        if self.row_report is not None:
            state["row_certificate"] = self.row_report
            state["native_status"] = s["status"]
            state["native_known_count"] = state["known_count"]
            state["native_open_output_count"] = len(state["open_outputs"])
            known = self.known(s)
            state["known_count"] = len(known)
            state["open_outputs"] = [w for w in state["open_outputs"] if w not in known]
            if self.row_known:
                frontier = sorted({w for row in self.rows for side in row for w in side if w not in known})
                state.update(frontier=frontier[:80], frontier_total=len(frontier))
            if s["status"] == "UNIQUE":
                state["unique_proof_source"] = "native"
            elif s["status"] == "NEEDS_ACTION" and not state["open_outputs"]:
                state["status"] = "UNIQUE"
                state["unique_proof_source"] = ("independent_row_replay" if self.row_report["status"] == "UNIQUE"
                                                else "native_and_independent_row_replay")
        if state["status"]=="NEEDS_ACTION" and state["open_outputs"]:
            state["proof_context"]=self.context(state["open_outputs"][0],self.known(s))
        return state

    def execute(self,name,q,rid):
        if name.startswith("__") or name=="report_nonunique":
            raise ValueError("unsupported unique-proof action")
        result=super().execute(name,q,rid)
        if name=="advance" and result["state"]["status"]=="NEEDS_ACTION" and self.row_report is None:
            self.replay_rows()
            result["state"]=self.compact()
        if name=="inspect":
            known=self.known(self.k.snapshot())
            result["proof_context"]=self.context(q["target"],known)
            result["target_known"]=q["target"] in known
        if name=="status" and "target_status" in result:
            for target in q.get("targets",[]):
                if target in self.row_known:
                    result["target_status"][str(target)]="PROVED"
        return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--case",required=True,type=Path)
    parser.add_argument("--raw",required=True,type=Path)
    args=parser.parse_args()
    folder=args.case
    folder.mkdir(parents=True,exist_ok=True)
    binding=folder/"context-identity.json"
    research=Path(__file__).resolve().parents[1]
    files=[Path(__file__),Path(__file__).with_name("residual.py"),Path(__file__).with_name("row_certificate.py")]
    files.extend(research/"inference_rules"/name for name in ("algebra.py","radix.py","replay.py","native_pass.py"))
    files.extend(research/"propagation"/name for name in ("propagate.py","check_steps.py"))
    files.extend(research/"curve_extension"/name for name in
                 ("curve_extension.py","bound_rows.py","branches.py","fixed_base.py",
                  "check_prime.py","subgroup-prime.json","bindings.json"))
    files.extend(research/"counterexample_checker"/name for name in ("canonical_r1cs.py","independent_r1cs.py"))
    identity={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    if binding.exists() and json.loads(binding.read_text())!=identity:
        raise ValueError("context generator changed during a run")
    binding.write_text(json.dumps(identity))
    output=sys.stdout
    with (folder/"worker.log").open("a",buffering=1) as log,contextlib.redirect_stdout(log):
        worker=UniqueWorker(folder,args.raw)
        if (folder/"row-certificate.json").exists():
            worker.replay_rows()
        try:
            for line in sys.stdin:
                req=json.loads(line)
                try:
                    value=worker.request(req)
                except Exception as exc:
                    value=dict(ok=False,message=str(exc))
                print(json.dumps(dict(value,id=req["id"])),file=output,flush=True)
        finally:
            invalidate(folder/"private")


if __name__=="__main__":
    main()
