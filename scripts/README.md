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
(cd supplement && python summarize.py)      # aggregate arithmetic checks for Tables 1-4 and Figure 7 non-Circom size aggregates
python scripts/make_tables_from_v23.py      # Tables 1-4 and Figures 3, 5, 6, 7 (all eight Table 3 configurations, including per-circuit Qwen union)
python scripts/time_accounting.py supplement/timing_rq1_unique_branch.csv
```

## 3. Full workflow

The main experiment snapshot is `research/parallel_evidence_5f36d5b903f9/` (see `release.json`). Batches are launched through the resource guard (`research/process_guard_v2/bounded_run.py`, systemd user units + cgroup v2):

```bash
# Environment for the model provider (JSON with base_url, model, api_key):
export AGENT_CREDENTIALS=/path/to/credentials.json
export AGENT_MODEL="<model-name>"

python research/process_guard_v2/bounded_run.py --seconds 259200 --memory 8589934592 \
  --unit consagent-demo --receipt runs/demo-guard.json -- \
  python research/parallel_evidence_5f36d5b903f9/batch50.py --mode portfolio \
    --manifest data/sample-286.json --run runs/demo \
    --seconds 1800 --evidence-memory-gib 16 --model-memory-gib 4 --jobs 24 --memory-gib 800
```

Layout expected by `batch50.py` / `run.py` / `counterexample_model.py`:
- raw circuits at `research/github_circom_top200_v1/keyword_top200/strict-inputs/<case>.r1cs` (see `data/README.md`; adjust `RAW` in `batch50.py` if your data lives elsewhere);
- release files under `research/<release>/`, with sibling modules `unique_context_v1`, `unique-compose-3CVor5ZV`, `sol_continuous_v1`, `smt_workspace_engine_v1`, `flash_full100_v1`, `nonunique_closure_v1`, `process_guard_v2`, `unique_followup`, `unique_only_pilot_20261201`, `unique_four`;
- cvc5 and the Picus/Racket toolchain configured via `CVC5`, `RACKET_BIN`, `RACKET_USER_COLLECTS`, `PICUS_REPO` (defaults point inside `$CONSAGENT_ROOT`).

### Ablation configurations

Using the same `batch50.py` entry point:

| Stage | Flag |
|---|---|
| Native propagation only | `--no-model --no-rules` |
| + structural rules, no secondary propagation | `research/parallel_evidence_basictools_noadvance_20261203/batch50.py` (or `--no-model --model-driven`) |
| + secondary propagation (no model) | `--no-model` |
| + model proof search (single/multi-round) | `--model-driven` (or default portfolio with model) |
| Full workflow | no ablation flag |

The per-stage columns in `supplement/rq2_stages_286.csv` record the cumulative outcomes used in Table 2.

### Model routing and failure handling

- `AGENT_PROVIDER=anthropic-sol` selects the alternative transport in `sol_transport.py`; otherwise the OpenAI-compatible direct client is used.
- `AGENT_DISABLE_FALLBACK=1` disables fallback routing; `AGENT_MODEL` selects the model; `AGENT_REFUND_429=1` with `AGENT_REFUND_CAP=21600` enables per-case 429 wait refunds (`qwen_clock.py`); `AGENT_TPM_LIMIT` controls request compaction (`request_fit.py`).
- Credentials are read only from the configured JSON file; no key is logged.

## 4. Counterexample-only branch

```bash
python scripts/baselines/run_cex_all.py \
  --release research/parallel_evidence_5f36d5b903f9 \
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
