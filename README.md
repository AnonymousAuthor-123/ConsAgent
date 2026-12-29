# ConsAgent

ConsAgent checks whether the declared inputs of an R1CS circuit over the BN254
scalar field uniquely determine its declared outputs. It combines a structural
proof engine (native propagation, five structural rules and proof composition),
a Proof Agent that selects local SMT proof tasks, a Witness Agent that searches
for counterexample assignment pairs, a coordinator that runs both branches in
parallel, and independent evidence checkers that accept only checked evidence.

This repository contains:

- the standalone structural proof engine and evidence checkers (`src/`, `run.py`),
  the Lean 4 formalization (`lean/`), and the evaluation circuit catalog
  (`datasets/`);
- the full workflow source of the evaluated system (`research/`): Proof Agent
  (`run.py`, `worker.py`, `model_feedback.py`, `slice_proof.py`), Witness Agent
  (`counterexample_model.py`, `counterexample.py`), evidence lane and
  full-circuit checks (`evidence_lane.py`, `full_decision.py`,
  `review_worker.py`), coordinator (`portfolio.py`, `batch50.py`,
  `portfolio_remote.py`, `bounded_run.py`), inference modules and verifiers,
  prompt templates (`PROMPT.txt`, `INDEXED_PROMPT.txt`, `PARALLEL.md`), and the
  main experiment release snapshot (`research/parallel_evidence_5f36d5b903f9/`)
  plus the ablation variant (`research/parallel_evidence_basictools_noadvance_20261203/`);
- the [statistical supplement](supplement/) and [paper reproduction guide](docs/REPRODUCTION.md)
  for the dataset, verification performance, component contributions and generalizability experiments
- scripts for independent evidence verification, table reconstruction, timing
  summaries, baseline adapters and release hygiene (`scripts/`);
- frozen sample manifests with SHA-256 hashes (`data/`) and documentation
  (`docs/`).

What is not included: third-party raw circuit binaries (acquisition/build
instructions and SHA-256 manifests are provided instead), API credentials,
raw model transcripts and logs, and real-circuit vulnerability audit records
(withheld pending security review and responsible disclosure).

## Quick start

Use Python 3.10 or later with the standard library. Run from the repository
root without Python's optimization flags. The examples are synthetic.

~~~sh
python3 run.py examples/fixed.r1cs
python3 run.py examples/choice.r1cs
python3 run.py examples/choice.r1cs --pair examples/pair.json --out evidence
~~~

The first command returns UNIQUE after replaying the proof. The second returns
OPEN, which means that the enabled rules left an output unresolved. The third
validates a supplied pair of complete assignments and returns NONUNIQUE_VERIFIED.
Use a new output directory on each invocation. Supplying that pair to the fixed
circuit instead returns REJECTED and exit code 1. Evidence directories contain
the original circuit and full assignments. Keep them private.

## Code map

The standalone runner starts from declared inputs and the constant wire.
It accepts version 1 R1CS over the BN254 scalar field.

| Module in src/ | Role |
|---|---|
| algebra.py | Projected row combinations and power chains (IR1, IR4) |
| radix.py | Bounded superincreasing decompositions (IR2) |
| canonical_pack.py, residual.py | Comparator-backed canonical encodings (IR3) and equation views |
| propagate.py, check_steps.py | Propagation and replay of signed-magnitude cases (IR5) |
| replay.py | Independent replay of algebra and bound certificates |
| checker.py | Validation of a supplied pair on the original constraints |
| canonical_r1cs.py, independent_r1cs.py | Separate binary readers |

The full evaluation workflow is not part of this standalone subset; see
`research/` for the complete agents and coordinator, and `docs/MODULE-MAP.md`
for the mapping between paper sections and modules.

## Full workflow source (research/)

- `research/parallel_evidence_5f36d5b903f9/`: main experiment release snapshot
  (24 files + `release.json`), including the dual-branch portfolio coordinator
  and prompts.
- `research/parallel_evidence_basictools_noadvance_20261203/`: ablation variant.
- `research/unique_context_v1/`, `unique-compose-3CVor5ZV/`,
  `sol_continuous_v1/`, `smt_workspace_engine_v1/kernel/`,
  `flash_full100_v1/`, `nonunique_closure_v1/`, `unique_followup/`,
  `unique_only_pilot_20261201/`, `unique_four/`, `process_guard_v2/`,
  `unique_deepseek_v1/`: proof worker, constraint kernel, verifiers, resource
  guard and LLM request helpers.
- Running the workflow requires Linux with systemd user units and cgroup v2
  (for `bounded_run.py`), Python 3.12+, cvc5 (used with `gb` and `split`
  configurations), a Picus/Racket toolchain for native checks, raw circuits
  arranged as described in `data/README.md`, and user-supplied model API
  credentials. See `scripts/README.md` for full-workflow, ablation
  (`--no-model`, `--no-rules`, `--model-driven`), counterexample-only and
  baseline invocations.

## Evidence verification (no solver, no API key)

~~~sh
python3 scripts/verify_evidence.py selftest
python3 scripts/verify_evidence.py unique k0018.r1cs <sha256> row-certificate.json
python3 scripts/verify_evidence.py nv <bundle_dir> --raw k0048.r1cs
~~~

The `unique` command replays a row certificate with an independent binary reader
and proof-step verifier. The `nv` command checks a supplied assignment pair with
two independent binary readers and exact modular arithmetic on all original
rows, and verifies `bundle.json` hash bindings.

## Checking the paper

Run from the repository root with Python 3.10 or later. No API keys or solver installation are needed for the statistical checks.

```sh
python3 scripts/make_tables_from_v23.py
```

| Paper | Experiment | Public inputs |
|---|---|---|
| Section 4.2 / 4.4 | Dataset composition (1,732 circuits) and the six R1CS row-count bins | Circom and non-Circom size bins |
| RQ1 (Section 5.1), Table 1 and Figures 3, 5, 6 | Verification performance on 1,110 Circom circuits | Six verdicts per circuit, verifier-overlap sets, and elapsed times for resolved cases |
| RQ2 (Section 5.2), Table 2 | Component contributions on 286 circuits | Cumulative stages within each branch |
| RQ3 (Section 5.3), Table 3 | Eight model configurations on the same 286 circuits | Six per-circuit series and two per-circuit Qwen series combining all runs per model |
| RQ3 (Section 5.3), Table 4 and Figure 7 | Generalization to five additional frontends | 622 circuits with four verifier outcomes each and row-count bins |

The [reproduction guide](docs/REPRODUCTION.md) maps each calculation to its input files.
See [timing](docs/TIMING.md) for the definition of elapsed time in Figure 6 ("time per selected run", earlier attempts excluded).

## Evaluation catalog

The 1,732 distinct SHA-256 digests in [the manifest](datasets/manifest.csv)
identify the exact compiled inputs. [The source catalog](datasets/sources.csv)
adds upstream repository, pinned revision, source path and recorded entry
metadata. Counts are Circom 1,110, arkworks 19, gnark 85, jsnark 115,
libsnark 13 and ZoKrates 390.

For an upstream source, substitute the recorded fields in
https://github.com/OWNER/REPOSITORY/blob/REVISION/SOURCE_PATH.
Repository contains both OWNER and REPOSITORY. Blank targets or parameters
indicate that no corresponding value was recorded. Some instances require
generated wrappers or frontend-specific drivers. Source revisions alone do
not guarantee bit-identical builds. For Circom the evaluation used
`--r1cs --sym --O0`. Use the upstream projects under their respective terms.

To check an existing corpus arranged as FRONTEND/SHA256.r1cs, run
`python3 datasets/check.py /path/to/corpus`. The script checks every file
without uploading anything.

The paper uses [the full Circom set](data/sample-1110.json) and [its 286-circuit subset](data/sample-286.json).

## Lean 4

Install elan, then run the following from the repository root.

~~~sh
cd lean
lake update
lake exe cache get
lake build
~~~

The Lean version and mathlib revision are pinned. The initial build requires
network access. ConsAgent.lean checks the main theorem names, including
consagent_sound and policy_sound. The theorems concern the formal calculus
under the assumptions in Soundness.lean. They do not certify the executable.

## Data availability

The anonymous repository contains the source code of ConsAgent (the complete
workflow including the Proof Agent, Witness Agent, coordinator, inference and
checking components, prompt templates, baseline adapters, and the Lean
formalization), the statistical supplement, dataset manifests with SHA-256 hashes,
and evidence verification tools. The repository does not redistribute third-party circuit binaries;
acquisition/build instructions and SHA-256 manifests are provided instead.
API credentials and raw model transcripts are not included; re-running the
agents requires user-supplied credentials and is non-deterministic. Automated
vulnerability-discovery results on real circuits are withheld pending security
review and responsible disclosure.

## License and third-party notices

The project license is to be selected before publication. Third-party
components (cvc5, Racket/Picus, ConsCS, CIVER, Lean, Python packages and
circuit repositories) retain their own licenses; see
`docs/RELEASE-CHECKLIST.md` and `docs/DATASETS.md`.

Sanitization note: relative to the internal frozen snapshot, only default
path/credential strings were replaced (credential defaults point to
`config/*.json`; `CONSAGENT_ROOT`, `CVC5`, `RACKET_BIN` and related paths are
environment-configurable). `research/PUBLIC-PATH-PATCHES.json` lists each
changed file with before/after SHA-256 and notes that `release.json` hashes
refer to the pre-sanitization copies. Existing `src/` files follow the
repository convention of stripped comments/docstrings; the full workflow files
under `research/` preserve the archived experiment snapshot.
