# Output and Evidence Formats

## 1. Verdicts

| Verdict | Meaning | Evidence |
|---|---|---|
| `UNIQUE` | Every declared output is proved uniquely determined by the declared inputs | Row certificate / proof record (`row-certificate.json` or the release-specific proof record) |
| `NONUNIQUE_VERIFIED` | Two complete assignments satisfy all original constraints, agree on declared inputs, and differ on at least one declared output | `bundle.json` binding `witnesses.json`, `result.json`, `circuit.r1cs` |
| `UNKNOWN` | Budget expired without sufficient evidence | none |
| `EVIDENCE_CONFLICT` | Branch evidence conflicts (internal state; requires manual review) | - |

## 2. Branch status fields

| Field | Values | Meaning |
|---|---|---|
| `stop_reason` (portfolio result) | `TIMEOUT`, `branches_finished`, `WORKFLOW_ERROR`, `CANCELLED` | `TIMEOUT`: budget expired; `branches_finished`: branches ended without a verdict |
| `unique_stop_reason` | `verified_all_declared_outputs`, `TIMEOUT`, `API_*`, `WORKFLOW_ERROR` | Internal stop reason of the UNIQUE branch |
| `status` (counterexample branch) | `NONUNIQUE_VERIFIED`, `STOPPED`, `DEADLINE` | `DEADLINE`: budget exhausted without a verified counterexample; `STOPPED`: model stopped voluntarily |
| `error` | string or `null` | Sanitized API/network/workflow error |

## 3. Files

### 3.1 NONUNIQUE evidence bundle (directory)

```
<case>/
  bundle.json      # filename -> sha256 map; includes witnesses.json, result.json, circuit.r1cs
  witnesses.json   # two complete assignments [w1, w2]; length = wire count; w[0] = 1; values in [0, p)
  result.json      # status, raw_sha256, primary, independent, trust_boundary, ...
  circuit.r1cs     # original R1CS (or provide the dataset file via --raw with matching sha256)
```

Key `result.json` fields: `status`, `raw_sha256`, `primary.checked_rows_per_witness`, `primary.same_inputs`, `primary.different_outputs`, `independent.rows_per_assignment`, `independent.same_inputs`, `independent.different_outputs`, `trust_boundary`.

Verification command:

```bash
python3 scripts/verify_evidence.py nv <bundle_dir> --raw <kXXXX.r1cs>
```

### 3.2 UNIQUE row certificate (`row-certificate.json`)

Top-level keys: `algebra`, `bounds`, optional `propagation`, and (for a few circuits) `curve_extension`. `algebra` and `bounds` bind `id` and `sha256` (raw R1CS digest) and record initial known wires, aliases, per-stage events and output coverage.

Verification command:

```bash
python3 scripts/verify_evidence.py unique <kXXXX.r1cs> <sha256> <row-certificate.json>
```

`curve_extension` certificates additionally require the symbol maps listed in `research/curve_extension/bindings.json` (`*.sym.gz`, included under `research/curve_extension/`).

### 3.3 Run-level files

- `stage.json` / `batch.json`: scheduler identity and configuration digests.
- `entry.json`: parallel entry point and evidence sources.
- `unique-proof.json` / `unique/result.json`: UNIQUE branch receipt summary.
- `model/result.json`, `provider-events.jsonl`: counterexample lane result and model request events (logs are not included in the public release).
- `evidence/`: evidence lane and full-circuit query records.

## 4. Verifier self-test

```bash
python3 scripts/verify_evidence.py selftest
```

The self-test uses `canonical_r1cs.write_control` to build a synthetic non-unique circuit and does not depend on third-party data.
