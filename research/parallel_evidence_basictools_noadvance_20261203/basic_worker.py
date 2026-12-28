"""Restrict model-driven UNIQUE to native propagation and general slice queries."""
import runpy
from pathlib import Path
_base = runpy.run_path(str(Path(__file__).with_name("worker.py")), run_name="basic_base")
DeepSeekWorker, serve, ProofView = (_base[k] for k in ("DeepSeekWorker", "serve", "ProofView"))

class BasicWorker(DeepSeekWorker):
    def replay_rows(self):
        raise ValueError("specialized row certificates disabled")

    def execute(self, name, arguments, rid):
        if name in {"submit", "try_packing", "schema", "diagnose", "compose_file", "submit_file", "advance"}:
            raise ValueError("specialized proof action disabled")
        return super().execute(name, arguments, rid)

if __name__ == "__main__":
    serve.EquationView = ProofView
    serve.UniqueWorker = BasicWorker
    serve.main()
