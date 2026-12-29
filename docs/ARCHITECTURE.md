# ConsAgent Architecture

ConsAgent decides whether the declared inputs of a BN254 R1CS circuit uniquely determine its declared outputs. The inputs are the original R1CS constraints, the constant wire, and the declared input/output wire indices. The outputs are `UNIQUE`, `NONUNIQUE_VERIFIED`, or `UNKNOWN` (plus the internal conflict state `EVIDENCE_CONFLICT`).

## Data flow

```
Original R1CS + declared inputs/outputs
        |
        +-- Parse and index (indexed_r1cs; canonical_r1cs; independent_r1cs)
        |
        +-- UNIQUE branch
        |     +-- Native propagation and structural reasoning
        |     |     inference_rules (algebra, radix, native_pass, replay),
        |     |     propagation (propagate, check_steps), canonical_pack, bounded_split
        |     +-- Proof records and replay: context_worker/row_certificate, check_steps, replay
        |     +-- Proof Agent: run, worker, model_feedback, slice_proof (cvc5 queries)
        |     +-- Evidence lane: evidence_lane, review_worker, full_decision
        |
        +-- Witness branch
        |     +-- counterexample_model, counterexample -> complete assignment pairs
        |     +-- Counterexample checker: canonical_r1cs, independent_r1cs, checker
        |
        +-- Coordinator
              +-- portfolio, batch50, portfolio_remote: aggregate branch evidence,
              |   enforce deadlines, detect conflicts, assign final verdicts
              +-- resource_guard/bounded_run.py: cgroup-v2 resource boundary and scheduling
```

## Proof branch (UNIQUE)

- **Native propagation and structural reasoning** start from the original rows and maintain the set `K` of variables proved unique. The five rule classes are implemented in `inference_rules/algebra.py` (row combinations and power chains, IR1/IR4), `inference_rules/radix.py` and the workflow `bounded_split.py` (bounded decompositions, IR2), the workflow `canonical_pack.py` (canonical encodings, IR3), and `propagation/propagate.py` (signed-magnitude cases, IR5). Every derivation keeps a replayable record (row IDs, coefficients, premises).
- **Proof Agent**: the model selects a target `q` and a supporting row set `S`; the worker constructs the two-execution query `Q = Phi_S(w) and Phi_S(w') and equal boundary and q differs`. `slice_proof.py` runs cvc5's `gb` configuration, checks the query digest, then rechecks with `split`; two UNSAT answers are required. SAT, UNKNOWN or timeout leave the proof state unchanged.
- **Proof composition**: row combination, bounded decomposition, canonical representation, power chains and signed-magnitude reasoning each produce proof records; merging accepts a fact only when its premises have been established.
- **Evidence lane**: runs in parallel with the model branch and records full-circuit and local-check results for the coordinator.

## Witness branch (NONUNIQUE)

- The Witness Agent constructs candidate assignment pairs (programs executed in a sandbox) and submits them. `counterexample_checker/checker.py` validates that both complete assignments satisfy all original rows, the constant wire is 1, the declared inputs agree, and at least one declared output differs.
- Validation uses two independent binary readers and exact modular arithmetic (`canonical_r1cs.py` and `independent_r1cs.py`); both must accept.
- Evidence is stored as `bundle.json` (file hash bindings), `witnesses.json`, `result.json` and `circuit.r1cs`.

## Aggregation and verdicts

- `portfolio.py` runs the two branches in parallel and aggregates evidence: only validated evidence yields `UNIQUE` or `NONUNIQUE_VERIFIED`; otherwise the case is `UNKNOWN`. Conflicting evidence is flagged `EVIDENCE_CONFLICT`.
- `batch50.py` schedules cases; `resource_guard/bounded_run.py` enforces per-unit memory, swap and wall-clock limits through systemd user units and cgroup v2.

## Trust boundary

- The Lean 4 formalization (`lean/`) covers the checking semantics (`checkPair`, `pair_sound`) and the final verdict (`verdict`, `consagent_sound`). It assumes that parsing, input/output mapping, imported facts, solver answers and evidence bindings satisfy their contracts.
- The Python implementation, the solver (cvc5) and the runtime environment are outside the Lean proof and require independent review.
- `UNKNOWN` means the budget expired without sufficient evidence; it is not a soundness verdict. The method does not prove functional correctness, and with no declared inputs the uniqueness statement holds vacuously.
