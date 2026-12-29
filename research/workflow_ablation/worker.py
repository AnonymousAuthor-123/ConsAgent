"""DeepSeek UNIQUE worker over the deployed native kernel and row verifier."""
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
DEPLOYED = RESEARCH / "context_worker"
FEEDBACK = RESEARCH / "proof_feedback"

# The native worker module is also named worker.py. The deployed adapter
# inserts proof_worker before it imports that module.
sys.path[:0] = [str(DEPLOYED), str(FEEDBACK)]
import serve
from row_certificate import P, make_proof, read, read_r1cs, verify_steps
from serve_feedback import FeedbackWorker
from serve_reduced import DifferenceView, shared_coefficient
from slice_proof import PositiveSlice


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source_rows(context):
    """Read raw zero-based IDs from the deployed view's range strings."""
    result = set()
    for item in context["equations"]:
        for key in ("rows", "boolean_rows"):
            for span in item.get(key, "").split(","):
                if span:
                    first, _, last = span.partition("-")
                    result.update(range(int(first), int(last or first) + 1))
        result.update(item.get("incidence_path_from_target", []))
    return result


class ProofView(DifferenceView):
    def build(self, target, known):
        context = super().build(target, known)
        focus = self.rep[target]
        shared = self.inputs | {self.rep[w] for w in known}
        rows = source_rows(context) | self.alias_ids(target)
        actions = []
        # Keep the suggested request small. The model can expand it via inspect
        # and rows. A subset still permits sound positive slice proofs.
        if rows and target not in known:
            direct = {i["row"] for i in context["equations"] if "row" in i}
            ordered = sorted(direct) + sorted(rows - direct)
            actions.append(dict(tool="try_slice", arguments=dict(target=target, rows=ordered[:64]),
                                selected_count=min(len(ordered), 64), available_count=len(ordered)))
        if "two_execution_difference" in context:
            for item in context["equations"]:
                if "row" not in item:
                    continue
                rhs = self.isolate(item["row"], focus)
                factors = shared_coefficient(rhs, shared) if rhs else None
                if factors:
                    upstream, _ = factors
                    actions.append(dict(tool="inspect", arguments=dict(target=upstream, limit=8)))
                    break
        pack_rule = None
        if any(item.get("max_unsigned_sum_below_field_modulus") is False for item in context["equations"]):
            pack_rule = "canonical_bits"
        else:
            for item in context["equations"]:
                i = item.get("row")
                if i is None:
                    continue
                q = self.q[i]
                if not q or any(len(m) > 1 for m in q):
                    continue
                magnitudes = [min(a % P, (-a) % P) for m, a in q.items() if m]
                if any(a >= 4 and a & (a - 1) == 0 for a in magnitudes):
                    pack_rule = "bounded_split"
                    break
        if pack_rule:
            actions.insert(0, dict(tool="try_packing", arguments=dict(target=target, rule=pack_rule),
                                   basis="Weighted digit relation in the displayed rows. The range proof still requires replay."))
        context["suggested_actions"] = actions
        return context


class WorkflowWorker(FeedbackWorker):
    def __init__(self, case, raw):
        if not __debug__:
            raise ValueError("independent proof replay requires Python assertions")
        self.feedback_known = set()
        self.packing_known = set()
        self.last_seed = None
        self.feedback_report = None
        super().__init__(case, raw)
        sources = (Path(__file__), HERE/"slice_proof.py", HERE/"canonical_pack.py", HERE/"bounded_split.py", FEEDBACK/"serve_feedback.py",
                   FEEDBACK/"serve_reduced.py", DEPLOYED/"serve.py", DEPLOYED/"row_certificate.py",
                   DEPLOYED/"residual.py")
        manifest = {str(p.relative_to(RESEARCH)): digest(p.read_bytes()) for p in sources}
        binding = self.case / "deepseek-workflow-identity.json"
        if binding.exists() and json.loads(binding.read_bytes()) != manifest:
            raise ValueError("DeepSeek UNIQUE workflow changed during a run")
        binding.write_text(json.dumps(manifest))

    def known(self, snapshot):
        return super().known(snapshot) | self.feedback_known | self.packing_known

    def replay_rows(self):
        super().replay_rows()
        self.refresh_feedback(self.k.snapshot())

    def refresh_feedback(self, snapshot):
        if not self.row_report or self.row_report["status"] != "OPEN":
            return
        # Only independently established facts enter a seed. Recompute from
        # the base every time the external premises change, including on resume.
        seed = set(self.row_known) | serve.certified_known(snapshot) | set(self.slice_known) | self.packing_known
        if seed == self.last_seed:
            return
        self.feedback_known = set()
        self.feedback_report = None
        if seed == set(self.row_known):
            self.last_seed = seed
            return
        base = Path(self.row_report["certificate"]).read_bytes()
        identity = self.k.identity()
        raw = Path(identity["raw"])
        if digest(base) != self.row_report["certificate_sha256"] or digest(raw.read_bytes()) != identity["raw_sha256"]:
            raise ValueError("feedback inputs changed")
        algebra = json.loads(base)["algebra"]
        header, rows = read(raw)
        independent, raw_rows = read_r1cs(raw)
        binding = dict(raw=identity["raw_sha256"], base=digest(base),
                       seed_sha256=digest(json.dumps(sorted(seed)).encode()))
        folder = self.case / "propagation"
        folder.mkdir(exist_ok=True)
        path = folder / (binding["seed_sha256"] + ".json")
        if not path.exists():
            current = set(seed)
            passes = []
            while True:
                proof, predicted = make_proof(header, rows, current, algebra)
                checked = verify_steps(raw_rows, independent[0], algebra, current, proof, P)
                if checked != predicted or not current <= checked:
                    raise ValueError("propagation and independent replay disagree")
                passes.append(proof)
                if checked == current or set(header["outputs"]) <= checked:
                    break
                current = checked
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(dict(binding=binding, passes=passes)))
            temp.replace(path)
        stored = path.read_bytes()
        bundle = json.loads(stored)
        if bundle["binding"] != binding:
            raise ValueError("feedback seed mismatch")
        current = set(seed)
        gains = []
        for proof in bundle["passes"]:
            checked = verify_steps(raw_rows, independent[0], algebra, current, proof, P)
            if not current <= checked:
                raise ValueError("replay lost previously proved wire")
            gains.append(len(checked - current))
            current = checked
        self.feedback_known = current - seed
        self.feedback_report = dict(gains_per_pass=gains, certificate=str(path), sha256=digest(stored))
        self.last_seed = seed

    def compact(self, s=None):
        snapshot = s or self.k.snapshot()
        self.refresh_feedback(snapshot)
        state = super().compact(snapshot)
        if self.row_report is not None and state["status"] == "UNIQUE" and snapshot["status"] != "UNIQUE":
            if self.slice_known or self.packing_known or self.feedback_known:
                state["unique_proof_source"] = "combined_positive_replay"
        if self.feedback_report:
            state["verified_feedback"] = self.feedback_report
        return state

    def context(self, target, known):
        context = super().context(target, known).copy()
        native = serve.certified_known(self.k.snapshot())
        boundary = [int(v["wire"][1:]) for v in context["shared_boundary"]]
        context["native_boundary_ids"] = [w for w in boundary if w in native]
        context["combined_boundary_ids"] = [w for w in boundary if w in known and w not in native]
        context["proof_scope"] = "try_slice shares verified wires across executions. Native submit uses native premises. Both require unconditional facts."
        return context

    def execute(self, name, arguments, rid):
        if name == "try_packing":
            return self.try_packing(arguments)
        result = super().execute(name, arguments, rid)
        if name in {"inspect", "status"}:
            known = self.known(self.k.snapshot())
            if name == "status":
                result["target_status"] = {str(w): "PROVED" if w in known else "OPEN" for w in arguments.get("targets", [])}
            else:
                for row in result["rows"]:
                    row["unknown"] = [w for w in row["unknown"] if w not in known]
        return result

    def try_packing(self, arguments):
        import bounded_split
        import canonical_pack
        checkers = {"canonical_bits": canonical_pack, "bounded_split": bounded_split}
        if set(arguments) != {"rule", "target"} or arguments["rule"] not in checkers:
            raise ValueError("expected packing rule and target wire")
        target = arguments["target"]
        if type(target) is not int or not 0 < target < self.h["wires"]:
            raise ValueError("invalid packing target")
        known = set(self.known(self.k.snapshot()))
        identity = self.k.identity()
        raw = Path(identity["raw"])
        if digest(raw.read_bytes()) != identity["raw_sha256"]:
            raise ValueError("original circuit digest changed")
        checker = checkers[arguments["rule"]]
        result = checker.prove(raw, known, target)
        proposed = set(result["proved_wires"])
        if not proposed - known:
            return dict(outcome="OPEN", rule=arguments["rule"], target=target,
                        reason=result.get("reason", "No new wire justified by this rule."), state=self.compact())
        binding = dict(raw_sha256=identity["raw_sha256"], rule=arguments["rule"], target=target,
                       known=sorted(known), certificate=result["certificate"])
        encoded = json.dumps(binding, sort_keys=True).encode()
        folder = self.case / "packing-proofs"
        folder.mkdir(exist_ok=True)
        path = folder / (digest(encoded) + ".json")
        path.write_bytes(encoded)
        frozen = json.loads(path.read_bytes())
        verified = set(checker.verify(raw, set(frozen["known"]), frozen["target"], frozen["certificate"]))
        if (verified - known != proposed - known or
                any(type(w) is not int or not 0 < w < self.h["wires"] for w in verified - known)):
            raise ValueError("packing proof and independent replay disagree")
        fresh = verified - known
        self.packing_known.update(fresh)
        self.refresh_feedback(self.k.snapshot())
        return dict(outcome="ACCEPTED", rule=arguments["rule"], target=target, added_count=len(fresh),
                    added_wires=sorted(fresh), receipt=str(path), state=self.compact())


class DeepSeekWorker(PositiveSlice, WorkflowWorker):
    pass


if __name__ == "__main__":
    serve.EquationView = ProofView
    serve.UniqueWorker = DeepSeekWorker
    serve.main()
