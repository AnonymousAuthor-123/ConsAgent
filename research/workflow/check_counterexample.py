"""Static and regression checks for the counterexample helpers.  No solver or model call."""
import hashlib
import io
import json
import os
import struct
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

# The lane runs on Linux; the local check may run on Windows.
for _name in ("O_NONBLOCK", "O_NOFOLLOW"):
    if not hasattr(os, _name):
        setattr(os, _name, 0)

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(RESEARCH / "counterexample_checker"))
from counterexample import (P, assignments_from_model, fuzz_pair, pair_valid,
                            read_header, residual)
from evidence_lane import check_candidate
from full_decision import write_query
from indexed_r1cs import IndexedR1CS
from portfolio import build_entry, report_signal
import nonunique_report
import r1cs_helper


def write_circuit(path, rows, wires, outputs, public, private):
    gates = bytearray()
    for row in rows:
        for side in row:
            gates += struct.pack("<I", len(side))
            for wire, value in side.items():
                gates += struct.pack("<I", wire) + value.to_bytes(32, "little")
    header = struct.pack("<I", 32) + P.to_bytes(32, "little")
    header += struct.pack("<IIIIQI", wires, outputs, public, private, 0, len(rows))
    labels = struct.pack("<%dQ" % wires, *range(wires))
    sections = [(1, header), (2, gates), (3, labels)]
    path.write_bytes(b"r1cs" + struct.pack("<II", 1, len(sections)) + b"".join(
        struct.pack("<IQ", kind, len(data)) + data for kind, data in sections))


def main():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        loose = root / "loose.r1cs"
        # wire 1 = output y, wire 2 = declared input x (unused), wire 3 = free t.
        write_circuit(loose, [({3: 1}, {0: 1}, {1: 1})], 4, 1, 0, 1)
        header = read_header(loose)
        assert header == (4, 1, 0, 1, 1), header

        model = """
sat
(model
  (define-fun a1 () F #f1m21888242871839275222246405745257275088548364400416034343698204186575808495617)
  (define-fun b1 () F #f2m21888242871839275222246405745257275088548364400416034343698204186575808495617)
  (define-fun s2 () F #f0m21888242871839275222246405745257275088548364400416034343698204186575808495617)
)
"""
        pair = assignments_from_model(model, header)
        assert pair is not None and len(pair[0]) == 4 and pair[0][0] == 1
        assert pair[0][1] == 1 and pair[0][2] == 0 and pair[1][1] == 2
        assert assignments_from_model("(model )", header) is None

        with r1cs_helper.R1CS(str(loose)) as helper:
            assert helper.boundary()["wires"] == 4
            assert helper.check([1, 0, 0, 0]) is None
            assert helper.check([1, 1, 0, 0])[0] == 0
        with IndexedR1CS(loose) as circuit:
            row = circuit.read(0)
            assert residual(row, [1, 0, 0, 0]) == 0
            assert residual(row, [1, 1, 0, 0]) == (P - 1) % P
            found = fuzz_pair(circuit, header, __import__("time").monotonic() + 20, 7)
            assert pair_valid(circuit, header, found)
            broken = [list(found[0]), list(found[1])]
            broken[1][1] = (broken[1][1] + 1) % P
            assert not pair_valid(circuit, header, broken)
            same_inputs = [list(found[0]), list(found[1])]
            same_inputs[1][2] = (same_inputs[1][2] + 1) % P
            assert not pair_valid(circuit, header, same_inputs)
        assert found is not None, "fuzzer missed a free output"
        a, b = found
        assert a[2] == b[2] and a[1] != b[1], (a, b)

        unique = root / "unique.r1cs"
        write_circuit(unique, [({2: 1}, {0: 1}, {1: 1})], 3, 1, 0, 1)
        with IndexedR1CS(unique) as circuit:
            assert fuzz_pair(circuit, read_header(unique),
                             __import__("time").monotonic() + 5, 11) is None

        # The legacy checker, not the fuzzer, admits the pair.
        raw_sha = hashlib.sha256(loose.read_bytes()).hexdigest()
        inbox = root / "inbox"
        inbox.mkdir()
        candidate = inbox / "candidate.json"
        candidate.write_text(json.dumps(found), encoding="ascii")
        run = root / "checked"
        run.mkdir()
        admitted = check_candidate(loose, raw_sha, candidate, run, {})
        assert admitted["status"] == "NONUNIQUE_VERIFIED", admitted

        # Query hints still only reorder; entry itself no longer comes from SAT.
        mid = dict(target=3, rows=[0])

        sink = io.BytesIO()
        record = dict(coverage=dict(original_rows=None, encoded_rows=0,
                                    declared_outputs=None, shared_inputs=None,
                                    complete=False))
        with IndexedR1CS(loose) as circuit:
            write_query(circuit, mid, sink, record, models=False)
        text = sink.getvalue().decode("ascii")
        assert "produce-models false" in text and "(get-model)" not in text
        assert record["hints"]["target_is_declared_output"] is False
        assert "ordering" in record["hints"]["effect"]
        sink = io.BytesIO()
        record = dict(coverage=dict(original_rows=None, encoded_rows=0,
                                    declared_outputs=None, shared_inputs=None,
                                    complete=False))
        with IndexedR1CS(loose) as circuit:
            write_query(circuit, mid, sink, record, models=True)
        assert "(get-model)" in sink.getvalue().decode("ascii")
        sink = io.BytesIO()
        record = dict(coverage=dict(original_rows=None, encoded_rows=0,
                                    declared_outputs=None, shared_inputs=None,
                                    complete=False))
        with IndexedR1CS(loose) as circuit:
            write_query(circuit, mid, sink, record, models=True, single_output=1)
        text = sink.getvalue().decode("ascii")
        assert "(assert (distinct a1 b1))" in text and "(assert (or" not in text

        record = nonunique_report.validate(
            "k0001", "a" * 64,
            {"reason": "wire 1 may be free", "rows": [0], "affected_outputs": [1]},
            [1])
        record["observed_monotonic"] = 10.0
        saved = nonunique_report.save(root / "unique", record)
        assert nonunique_report.latest(root / "unique")["report_id"] == saved["report_id"]
        report = dict(saved, case="k0001", raw_sha256="a" * 64,
                      observed_monotonic=10.0, reason=record["reason"],
                      rows=record["rows"], affected_outputs=record["affected_outputs"])
        class Args:
            case = "k0001"
            expected_sha256 = "a" * 64
        assert report_signal(root, Args, 0.0, 100.0)["reason"] == record["reason"]
        from_report = build_entry("k0001", "a" * 64, 20.0, (4, 1, 0, 1, 1), report)
        assert from_report["trigger"] == "parallel_start", from_report
        assert from_report["sources"] == ["parallel_start", "model_report"]
        assert from_report["hypothesis"]["affected_outputs"] == [1]
        parallel = build_entry("k0001", "a" * 64, 20.0, (4, 1, 0, 1, 1), None)
        assert parallel["trigger"] == "parallel_start" and parallel["sources"] == ["parallel_start"]

        import full_decision
        import review_worker
        entry = dict(case="k0001", raw_sha256="a" * 64, trigger="first_sat",
                     target=None, rows=[])
        model_text = """
sat
(model
  (define-fun a1 () (_ FiniteField 21888242871839275222246405745257275088548364400416034343698204186575808495617) #f1m21888242871839275222246405745257275088548364400416034343698204186575808495617)
  (define-fun b1 () (_ FiniteField 21888242871839275222246405745257275088548364400416034343698204186575808495617) #f2m21888242871839275222246405745257275088548364400416034343698204186575808495617)
)
"""
        original = full_decision.run_query
        full_decision.run_query = lambda *a, **k: ("sat", model_text)
        try:
            candidate = full_decision.model_attempt(
                loose, entry, __import__("time").monotonic() + 30,
                (4, 1, 0, 1, 1), 5)
            assert candidate["status"] == "candidate", candidate
            assert len(candidate["assignments"][0]) == 4
            full_decision.run_query = lambda *a, **k: ("unknown", "")
            unavailable = full_decision.model_attempt(
                loose, entry, __import__("time").monotonic() + 30,
                (4, 1, 0, 1, 1), 5)
            assert unavailable["status"] == "unavailable", unavailable
            full_decision.run_query = lambda *a, **k: ("sat", model_text)
            targeted = full_decision.targeted_attempt(
                loose, entry, __import__("time").monotonic() + 30,
                (4, 1, 0, 1, 1), preferred_output=1)
            assert targeted["status"] == "candidate" and targeted["output"] == 1, targeted
            full_decision.run_query = lambda *a, **k: ("unsat", "")
            all_unsat = full_decision.targeted_attempt(
                loose, entry, __import__("time").monotonic() + 30,
                (4, 1, 0, 1, 1))
            assert all_unsat["status"] == "unsat", all_unsat
        finally:
            full_decision.run_query = original

        target = review_worker.publish_pair(inbox, found, "unit-publish")
        assert json.loads(target.read_text()) == [list(found[0]), list(found[1])]
        assert target.name == "unit-publish.json"
        assert fuzz_pair(None, (4, 1, 0, 1, 1),
                         __import__("time").monotonic(), 1, max_rows=0) is None

        model_record = {"model": {"status": "candidate", "assignments": [[1], [2]]}}
        assert review_worker.model_candidate(model_record, False)
        assert not review_worker.model_candidate(model_record, True)
        assert not review_worker.model_candidate({"model": {"status": "unparsed"}}, False)
        assert not review_worker.lane_verified(Path(tmp) / "missing")

        import counterexample_model
        agent_entry = dict(case="k0001", raw_sha256=raw_sha, trigger="elapsed_threshold",
                           full_status="sat", target=None, target_is_declared_output=False,
                           inbox=str(root / "model-inbox"))
        calls = []
        def fake_transport(payload, timeout):
            calls.append(payload)
            if len(calls) == 1:
                tool = {"name": "diagnose", "arguments": json.dumps({
                    "summary": "wire 1 is not determined by wire 3",
                    "outputs": [1], "rows": [0], "wires": [3]})}
            else:
                tool = {"name": "submit", "arguments": json.dumps({"path": "pair.json"})}
            return {"choices": [{"message": {"tool_calls": [{
                "id": "call-%d" % len(calls), "type": "function", "function": tool}]}}],
                "usage": {"total_tokens": 1}}
        agent = counterexample_model.Agent(loose, agent_entry, root / "model-lane",
                                           __import__("time").monotonic() + 20,
                                           transport=fake_transport)
        broken_pair = [list(found[0]), list(found[1])]
        broken_pair[1][1] = (broken_pair[1][1] + 1) % P
        diagnostic = agent.pair_diagnostic(broken_pair)
        assert diagnostic["first_violation"]["row"] == 0, diagnostic
        (agent.scratch / "pair.json").write_text(json.dumps([list(found[0]), list(found[1])]))
        try:
            agent.dispatch("submit", {"path": "pair.json"})
            assert False, "submit before diagnose must fail"
        except ValueError as exc:
            assert "diagnose" in str(exc), exc
        model_result = agent.run()
        assert model_result["status"] == "NONUNIQUE_VERIFIED", model_result
        assert json.loads((root / "model-lane" / "diagnosis.json").read_text())["outputs"] == [1]
        assert calls and agent.rows([0])[0]["id"] == 0
        agent.close()
        assert list((root / "model-inbox").glob("model-*.json"))

        # Static: the NONUNIQUE helpers cannot reach a model API and the full
        # query is not rerun on unknown/timeout.
        import ast
        for name in ("counterexample.py", "review_worker.py"):
            tree = ast.parse((HERE / name).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    roots = {alias.name.split(".")[0] for alias in node.names}
                elif isinstance(node, ast.ImportFrom):
                    roots = {(node.module or "").split(".")[0]}
                else:
                    continue
                assert not roots & {"urllib", "http", "socket", "requests", "openai"}, (name, roots)
        source = (HERE / "full_decision.py").read_text(encoding="utf-8")
        assert source.count("model_attempt(") == 2  # definition plus one guarded call
        assert 'if record["status"] == "sat":' in source
        worker_source = (HERE / "review_worker.py").read_text(encoding="utf-8")
        assert worker_source.count('"full_decision.py"') == 1
        assert "fuzz_pair" not in worker_source
        run_source = (HERE / "run.py").read_text(encoding="utf-8")
        assert 'report_nonunique' not in run_source
        assert 'NONUNIQUE_REPORT' not in run_source
        assert 'finish_open' not in run_source
        portfolio_source = (HERE / "portfolio.py").read_text(encoding="utf-8")
        assert portfolio_source.count('"counterexample_model.py"') == 1
        assert 'parallel_start' in portfolio_source
        batch_source = (HERE / "batch50.py").read_text(encoding="utf-8")
        assert "--model-memory-gib" in batch_source
        assert "trigger_seconds" not in portfolio_source
        assert "trigger-seconds" not in batch_source
        model_source = (HERE / "counterexample_model.py").read_text(encoding="utf-8")
        assert "dsh" not in model_source.lower()
        assert "/circuit.r1cs" in model_source and "pair_diagnostic" in model_source
        assert "200000" not in model_source
        assert "api_key" in model_source and "payload" in model_source
    print(json.dumps({"checks": 34, "status": "PASS"}))


if __name__ == "__main__":
    main()
