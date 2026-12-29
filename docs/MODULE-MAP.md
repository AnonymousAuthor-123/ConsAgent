# Module and Paper Map

All paths are relative to the repository root.

| Paper section / function | Module | Path |
|---|---|---|
| Section 2: raw constraints and wire indices | R1CS readers | `research/workflow/indexed_r1cs.py`, `research/counterexample_checker/canonical_r1cs.py`, `independent_r1cs.py` |
| Section 3.1: native propagation | Native UCP | `research/workflow/bounded_split.py`, `research/propagation/propagate.py`, `research/inference_rules/native_pass.py` |
| Section 3.1: five rules, IR1/IR4 | Row combinations, power chains | `research/inference_rules/algebra.py` |
| Section 3.1: IR2 | Bounded decompositions | `research/inference_rules/radix.py`, `research/workflow/bounded_split.py` |
| Section 3.1: IR3 | Canonical representation | `research/workflow/canonical_pack.py` |
| Section 3.1: IR5 | Signed magnitude | `research/propagation/propagate.py` |
| Section 3.1: replay | Step and row certificate verification | `research/propagation/check_steps.py`, `research/context_worker/row_certificate.py`, `research/inference_rules/replay.py` |
| Section 3.2: proof state and local queries | Proof Agent, worker, feedback | `research/workflow/run.py`, `worker.py`, `indexed_worker.py`, `model_feedback.py`, `slice_proof.py` |
| Section 3.2: full-circuit check | Evidence lane / full decision | `research/workflow/full_decision.py`, `evidence_lane.py`, `review_worker.py` |
| Section 3.3: assignment-pair checking | Counterexample checker | `research/counterexample_checker/checker.py` (`canonical_r1cs.py`, `independent_r1cs.py`) |
| Section 3.3: counterexample search | Witness Agent | `research/workflow/counterexample_model.py`, `counterexample.py` |
| Section 3.4: aggregation and verdicts | Coordinator | `research/workflow/portfolio.py`, `batch50.py`, `portfolio_remote.py` |
| Resource boundary | Guard | `research/resource_guard/bounded_run.py` |
| LLM transport and request control | Model interface | `research/workflow/sol_transport.py`, `research/llm_runtime/request_fit.py`, `qwen_clock.py`, `tpm_bucket.py` |
| Prompts | Proof / Witness Agent | `research/workflow/PROMPT.txt`, `INDEXED_PROMPT.txt`, `PARALLEL.md` |
| Section 3.3-3.4: formalization | Lean 4 project | `lean/` (`Soundness.lean`, `Trace.lean`, `Composition.lean`, `verify.py`, ...) |
| Statistical checks | Derived tables | `supplement/summarize.py`, `scripts/check_paper_tables.py` |

Supporting workflow modules: `research/context_worker/` (row certificate worker), `research/proof_feedback/` (feedback adapter), `research/proof_worker/` (persistent proof worker), `research/smt_engine/kernel/` (constraint kernel and native runner), `research/remote_transport/` (worker transport), `research/curve_extension/` (curve-extension certificates and symbol bindings). `research/workflow/` is the main experiment snapshot; `research/workflow_ablation/` is the ablation variant.
