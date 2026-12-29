# Scripts

## 1. Evidence verification (no solver, no API)

```bash
python scripts/verify_evidence.py selftest
python scripts/verify_evidence.py unique <kXXXX.r1cs> <sha256> <row-certificate.json>
python scripts/verify_evidence.py nv <bundle_dir> --raw <kXXXX.r1cs>
```

- `unique` replays a row certificate with the bundled independent reader and proof-step verifier.
- `nv` checks a NONUNIQUE pair with `canonical_r1cs` and `independent_r1cs` (two independent binary readers + exact modular row arithmetic) and verifies `bundle.json` hash bindings.
- Exit code 0 = verified. Details in `docs/OUTPUT-FORMAT.md`.

## 2. Statistical tables and timing

```bash
(cd supplement && python summarize.py)      # aggregate arithmetic checks for Tables 2-5 and Figure 7 non-Circom size aggregates
python scripts/check_paper_tables.py      # Tables 1-5 and Figures 3, 5, 6, 7 (all eight Table 4 configurations, including per-circuit Qwen union)
python scripts/time_accounting.py supplement/timing_rq1_unique_branch.csv
```

## 3. Full workflow

The main experiment snapshot is `research/workflow/`. Batches are launched through the resource guard (`research/resource_guard/bounded_run.py`, systemd user units + cgroup v2; default slice `consagent-research.slice`):

```bash
# Environment for the model provider (JSON with base_url, model, api_key):
export AGENT_CREDENTIALS=/path/to/credentials.json
export AGENT_MODEL="<model-name>"

python research/resource_guard/bounded_run.py --seconds 259200 --memory 8589934592 \
  --unit consagent-demo --receipt runs/demo-guard.json -- \
  python research/workflow/batch50.py --mode portfolio \
    --manifest data/sample-286.json --run runs/demo \
    --seconds 1800 --evidence-memory-gib 16 --model-memory-gib 4 --jobs 24 --memory-gib 800
```

Layout expected by `batch50.py` / `run.py` / `counterexample_model.py`:
- raw circuits at `research/dataset/circom/<case>.r1cs` (see `data/README.md`; adjust `RAW` in `batch50.py` if your data lives elsewhere);
- workflow code under `research/workflow/` (or `research/workflow_ablation/`), with sibling modules `context_worker`, `proof_feedback`, `proof_worker`, `smt_engine`, `remote_transport`, `counterexample_checker`, `resource_guard`, `propagation`, `inference_rules`, `curve_extension`;
- cvc5 and the Picus/Racket toolchain configured via `CVC5`, `RACKET_BIN`, `RACKET_USER_COLLECTS`, `PICUS_REPO` (defaults point inside `$CONSAGENT_ROOT`).

### Ablation configurations

Using the same `batch50.py` entry point:

| Stage | Flag |
|---|---|
| Native propagation only | `--no-model --no-rules` |
| + structural rules, no secondary propagation | `research/workflow_ablation/batch50.py` (or `--no-model --model-driven`) |
| + secondary propagation (no model) | `--no-model` |
| + model proof search (single/multi-round) | `--model-driven` (or default portfolio with model) |
| Full workflow | no ablation flag |

The per-stage columns in `supplement/rq2_stages_286.csv` record the cumulative outcomes used in Table 3.

### Model routing and failure handling

- `AGENT_PROVIDER=anthropic-sol` selects the alternative transport in `sol_transport.py`; otherwise the OpenAI-compatible direct client is used.
- `AGENT_DISABLE_FALLBACK=1` disables fallback routing; `AGENT_MODEL` selects the model; `AGENT_REFUND_429=1` with `AGENT_REFUND_CAP=21600` enables per-case 429 wait refunds (`qwen_clock.py`); `AGENT_TPM_LIMIT` controls request compaction (`request_fit.py`).
- Credentials are read only from the configured JSON file; no key is logged.

## 4. Counterexample-only branch

```bash
python scripts/baselines/run_cex_all.py \
  --release research/workflow \
  --cases cases.json --out runs/cex-demo --seconds 1800 --jobs 8 --memory-gib 8
```

`cases.json` is a list of `[case_id, r1cs_sha256]` pairs. Results use the branch vocabulary `NONUNIQUE_VERIFIED` / `STOPPED` / `DEADLINE`.

## 5. Baseline adapters

`scripts/baselines/` contains adapters for the evaluated baselines:
- `batch_tools.py <picus|zkfuzz>`: runs Picus or zkFuzz over a benchmark set (environment variables `PLTCOLLECTS`/`PLTCONFIGDIR` are set from `$CONSAGENT_ROOT/tools/racket-root`).
- `batch_conscs.py`: runs ConsCS `analyze_circuit.py` over `.r1cs` benchmarks.
- `frontend_six_runner.py`: runs Picus, ConsCS and flat CIVER over the frozen six-frontend matrices.

These adapters require the corresponding third-party repositories/tool builds under `$CONSAGENT_ROOT/repos` (e.g. `ConsCS`, `Picus`, `zkFuzz`, CIVER-flat) and a Racket root under `$CONSAGENT_ROOT/tools/racket-root`. The third-party binaries are not bundled; use the versions listed in the paper and verify outputs against the de-identified aggregate tables in `supplement/`.

## 6. Release hygiene

```bash
python scripts/anonymize_scan.py <public_dir>
python scripts/make_manifest.py <public_dir> --json <public_dir>/MANIFEST.json
```
