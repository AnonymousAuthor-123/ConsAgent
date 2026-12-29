# Prompts and Agent Protocol

The agent prompts are stored in `research/workflow/`:

- `PROMPT.txt`: Proof Agent (UNIQUE branch) task prompt: two-execution semantics, target/row selection, `try_slice`, `try_packing`, handling of SAT/UNKNOWN, and the constraint to only prove uniqueness (never construct counterexamples).
- `INDEXED_PROMPT.txt`: supplementary prompt for the indexed worker on large circuits.
- `PARALLEL.md`: describes the parallel two-branch protocol and evidence acceptance.
- `research/workflow_ablation/` contains the corresponding ablation prompt files (`PROMPT.txt`, `INDEXED_PROMPT.txt`, `BASIC_PROMPT.txt`).

Deterministic tools and state are provided by the worker; the prompts do not add implicit rules:

- `inspect` / `rows`: read original rows and current residual equations;
- `try_slice(target, rows)`: submit a local cvc5 query (`gb` followed by `split`);
- `try_packing(target, rule)`: submit a proof for binary packing/splitting (`canonical_bits` or `bounded_split`);
- Witness branch: the model submits candidate assignment pairs only through tools; the independent checker validates them.

Model request protocol parameters are recorded in the run configuration: 1,800 s nominal budget per case, `max_tokens=16000`, context refresh when the prompt exceeds a size threshold, and provider-specific error, retry and rate-limit semantics in `research/workflow/sol_transport.py` and `research/llm_runtime/request_fit.py` / `qwen_clock.py`. Credentials are read from a JSON file configured through environment variables; keys are never logged.
