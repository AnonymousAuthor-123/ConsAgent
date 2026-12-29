# Two-branch workflow

`batch50.py --mode portfolio` reads a frozen manifest containing `sample` and `input_sha256`. For every case, the UNIQUE branch and the independent NONUNIQUE branch (full-circuit query, pair lane, model counterexample lane) run in parallel from the start and share one 1,800-second deadline. No first-SAT event, report, or timer is needed to start a branch; the clock starts when the case begins.

## Where independent checking starts

`evidence/entry.json` binds the case ID and the raw file SHA-256. When a slice is triggered it also carries the target wire, original row IDs and receipt reference; for a clock trigger the target is empty and the row list is empty. Both entry points work without model explanations, partial assignments, or earlier counterexamples.

- `full_decision.py` encodes two complete copies of the circuit sharing all declared inputs and requiring at least one declared output to differ. Slice hints only affect row and output ordering. The status, coverage and digest of the full query are recorded in `evidence/full-result.json`.
- `evidence_lane.py` watches the per-case candidate directory. When the caller has two complete assignments, it publishes a JSON file containing the two arrays under a unique file name via an atomic rename. The independent pair checker validates all original rows, identical declared inputs, and different declared outputs. On acceptance it stores an evidence bundle; on rejection it records the reason and keeps watching.

The UNIQUE branch has no report tool and no `finish_open` or other stop tool: it keeps propagating and proving until the worker proves all declared outputs or the case deadline expires. The independent counterexample lane runs in parallel from the start and needs no hint from the UNIQUE branch; `entry.sources` only contains `parallel_start`.

## After the full-circuit decision

The parallel entry carries no local-SAT target or rows: `target` is empty and `rows` is empty, and the full query always encodes all original rows and all declared outputs.

- `sat`: `full_decision.py` issues one separate model-enabled query with the remaining time and parses two complete assignment candidates. Candidates undergo local row checks and are then atomically published to the independent checker; only checker acceptance yields `NONUNIQUE_VERIFIED`. The model query is not a second vote on the verdict: failure or timeout does not turn `sat` into `timeout`.
- `unknown` / `timeout`: the same query is not retried unchanged. Declared outputs are isolated one by one (at most four, declared-output targets first), each in a smaller-budget single-output model-enabled query; these are different and usually smaller queries, and their `sat` candidates also go to the independent checker.
- `unsat`: no full counterexample exists; the pair lane keeps waiting until the deadline but produces no candidate. The main status still requires a proof from the UNIQUE branch.

## Model counterexample lane

`counterexample_model.py` runs from the start of each case in its own cgroup unit alongside the UNIQUE/full queries (default 4 GiB), without requiring a report or slice trigger. It uses only the raw R1CS and the declared inputs/outputs; its memory is accounted separately from the full query, so an OOM in the full query does not kill the model lane. It runs a chat/completions tool loop with a 16k output cap:

- `info`, `rows`: inspect boundaries and original rows;
- `diagnose`: record an attribution hypothesis first (output wire, decisive rows/free signals, mechanism); a `submit` before this call is rejected;
- `artifact`: read a previously written script/candidate in scratch;
- `python`: run Python in a bwrap-isolated scratch directory with no network; the raw R1CS is mounted read-only at `/circuit.r1cs`, and `/work/r1cs.py` provides streaming access (`header/rows/read_row/check`) instead of a `rows.json` limited to 200k rows;
- `submit`: submit two complete assignments; the independent pair checker returns `NONUNIQUE_VERIFIED` or a rejection reason including the first violated row/residual or first input mismatch;
- `finish`: give up and record the obstacle.

`diagnose` is a hypothesis, not evidence; `diagnosis.json` only explains that the model attributed the issue before constructing candidates. HTTP 429/5xx mean the request was not processed and trigger bounded backoff retries without double billing; transport timeouts are not retried, and the remaining time is governed by the case deadline.

The model is responsible for the semantic choices that fixed rules cannot make: deciding from sparse local information how to construct a complete witness and which free signals and rows to use. It cannot generate or certify evidence; only the independent checker triggered by `submit` counts, and accepted candidates are also published to the checker inbox.

`model-check.json`, `model-lane/result.json` and `entry.json` only record candidate provenance and are not evidence. `submit` itself calls the same independent pair checker and writes `verify-NNN/bundle.json`; if the evidence lane exits before consuming a candidate (e.g., due to OOM), `conclusions` validates the model lane's checker receipt (binding raw SHA, bundle hash and case time window) and uses it.

The evidence lane (full query + candidate checker) defaults to 16 GiB. cvc5 has no memory-limit option, so a hard uniqueness query may OOM the whole unit; in that case the portfolio treats early worker exit as an infrastructure failure and restarts with a fresh unit and receipt up to three times instead of reporting OOM as a case verdict. The first restart still runs the full query; later attempts use `--lane-only` to retain only the candidate check, avoiding repeated OOM kills of the checker. The model lane has its own memory budget and is unaffected by that unit.

## Results

The per-case `result.json` stores `status` and `full_check_status` separately. Main status `UNIQUE` requires the UNIQUE worker to prove all declared outputs; `NONUNIQUE_VERIFIED` requires both complete assignments to pass the checker. Main status becomes `NONUNIQUE_VERIFIED` only after a complete pair passes the checker, and `UNIQUE` after every declared output is proved unique; there is no early-exit route for UNIQUE. Either branch producing complete evidence stops both branches for the case. If accepted evidence on the same raw circuit contradicts itself, receipts are kept and the case is marked `EVIDENCE_CONFLICT`. Independent solver `sat`/`unsat` results are tallied separately; with only that decision, the main status remains `UNKNOWN`.

The batch `batch.json` stores main-status counts and full-circuit decision counts. The scheduler reserves memory budgets for the UNIQUE worker, the independent-check worker and the controller of each active case. The model consumes evidence from the UNIQUE branch and the NONUNIQUE counterexample lane; both branches share the same case deadline.
