# Reproducing the paper

Run `python3 scripts/make_tables_from_v23.py` from the repository root. The script uses the Python standard library. Paths below are relative to `supplement/` unless specified otherwise.

## Section 4. Experimental design

The evaluation unit is a compiled circuit. Table 1 groups circuits by R1CS row count. Each bin includes its upper bound. Count one record per circuit in `v23/circom_diag.csv` and `v23/external.csv`. The [dataset catalog](../datasets/manifest.csv) identifies compiled inputs by SHA-256.

The [sample manifests](../data/README.md) fix the 1,110 Circom circuits and the shared 286-circuit subset for RQ2 and the model comparison. The script checks the subset against the stage records and all six available per-circuit model series. The earlier 268-circuit cohort is archival. The manifests identify the selected instances but do not reproduce the random draw.

A circuit is resolved when its verdict is UNI or NON. RR is the percentage resolved among all circuits in the group, including unresolved cases in the denominator. Relative gain divides the difference in resolved counts by the comparator count. A percentage-point difference subtracts the two resolution rates before rounding.

## RQ1. Verification performance

- **Table 2** groups `v23/circom_diag.csv` by verifier. The baseline union counts a circuit once if any of the five baselines resolved it.
- **Figure 3** groups circuits by the exact set of verifiers that resolved them. Overlap measures coverage even when verdicts disagree. Exclusive coverage and the net difference in counts are distinct.
- **Figure 4** illustrates two cases discussed in Section 5.1.1. It contains source excerpts.
- **Figure 5** computes each verifier's RR within each Circom size bin.
- **Figure 6** uses `elapsed.csv`. The script checks verdicts against Table 2 inputs and reconstructs the cumulative counts at the thresholds in `figure6.csv`. See [timing](TIMING.md).

## RQ2. Component contributions

Table 3 uses `rq2_stages_286.csv`. Within each branch, credit a circuit to the first stage that resolves it. Each row reports cumulative coverage over all 286 circuits. Added counts and relative gains compare adjacent stages in the same branch.

| Branch | Fields in stage order |
|---|---|
| Proof | `native` (UCP), `stage2` (structural reasoning), `no_model_unique` (composition and propagation), `model_unique` (Proof Agent) |
| Witness | `no_model_cex` (direct SMT), `oneshot` (single response), `full` (feedback-guided iteration) |

## RQ3. Generalizability

**Table 4.** In a combination, the primary model handles the task first. Flash takes over on a safety refusal. The script groups `v23/model_matrix.csv` by configuration for the four commercial models and two combinations. The two Qwen rows in `table4_qwen.csv` are copied from the paper. Only their arithmetic can be checked here. Per-circuit comparisons across all eight configurations require additional records.

**Table 5.** Group `v23/external.csv` by frontend. Compare ConsAgent separately with Picus, ConsCS and flat CIVER. The pooled row uses the 622 individual outcomes. The supplementary non-Circom size breakdown uses those same circuits.

## Additional checks and reruns

- `python3 supplement/summarize.py` provides a separate arithmetic check from frequency tables and aggregates.
- `python3 scripts/verify_evidence.py selftest` exercises the evidence checker on synthetic inputs. Checking a specific proof or counterexample requires the matching R1CS and evidence files.
- [Workflow commands](../scripts/README.md) cover full runs, ablations and baselines. Section 4.5 reports Ubuntu 24.04.5 LTS, two 96-core AMD EPYC 9654 processors, 1.5 TiB RAM, a nominal 1,800 seconds per circuit and a 128 GiB per-task ceiling. Local proofs require UNSAT under both cvc5 configurations. The default model route is GPT-6.1-Sol to DeepSeek-V4-Flash. Record model versions, sampling settings, budgets and retries when rerunning. Model responses can vary.
