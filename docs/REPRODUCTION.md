# Reproducing the paper

Run `python3 scripts/check_paper_tables.py` from the repository root. The script uses the Python standard library. Paths below are relative to `supplement/` unless specified otherwise.

## Section 4. Experimental design

The evaluation unit is a compiled circuit. **Table 1** gives the circuit size distribution over six R1CS row-count ranges defined in Section 4.2.3 (`[0,100]`, `(100,1,000]`, `(1,000,10,000]`, `(10,000,100,000]`, `(100,000,1,000,000]`, `>1,000,000`; each range includes its upper bound): Circom 363/258/256/87/88/58 (1,110), non-Circom 312/114/79/74/39/4 (622), total 675/372/335/161/127/62 (1,732). Count one record per circuit in `per_circuit/circom_diag.csv` and `per_circuit/external.csv`; the script checks these counts. The [dataset catalog](../datasets/manifest.csv) identifies compiled inputs by SHA-256.

The [sample manifests](../data/README.md) fix the 1,110 Circom circuits and the shared 286-circuit subset for RQ2 and the model comparison. The script checks the subset against the stage records and all eight model series in Table 4. The earlier 268-circuit cohort is archival. The manifests identify the selected instances but do not reproduce the random draw.

A circuit is resolved when its verdict is UNI or NON. RR is the percentage resolved among all circuits in the group, including unresolved cases in the denominator. Relative gain divides the difference in resolved counts by the comparator count. A percentage-point difference subtracts the two resolution rates before rounding.

## RQ1. Verification performance (Section 5.1)

- **Table 2** groups `per_circuit/circom_diag.csv` by verifier. The baseline union counts a circuit once if any of the five baselines resolved it.
- **Figure 3** groups circuits by the exact set of verifiers that resolved them. Overlap measures coverage even when verdicts disagree. Exclusive coverage and the net difference in counts are distinct.
- **Figure 4** illustrates two cases discussed in Section 5.1.1. It contains source excerpts and no data file.
- **Figure 5** computes each verifier's RR within each Circom size bin.
- **Figure 6** uses `elapsed.csv`. The script checks verdicts against Table 2 inputs and reconstructs the cumulative counts at the thresholds in `figure6.csv`. See [timing](TIMING.md).

## RQ2. Component contributions (Section 5.2)

**Table 3** uses `rq2_stages_286.csv`. Within each branch, credit a circuit to the first stage that resolves it. Each row reports cumulative coverage over all 286 circuits. Added counts and relative gains compare adjacent stages in the same branch.

| Branch | Fields in stage order |
|---|---|
| Proof | `native` (UCP), `stage2` (structural reasoning), `no_model_unique` (composition and propagation), `model_unique` (Proof Agent) |
| Witness | `no_model_cex` (direct SMT), `oneshot` (single response), `full` (feedback-guided iteration) |

## RQ3. Generalizability (Section 5.3)

**Table 4.** In a combination, the primary model handles the task first and Flash takes over on a safety refusal. The script groups `per_circuit/model_matrix.csv` by configuration for the four commercial models and two combinations, and reads `per_circuit/qwen_matrix_286.csv` for the two open-source models (Qwen3.5-27B and Qwen3.5-9B). Each Qwen circuit combines all recorded Qwen runs for that model: UNI if any run yielded UNIQUE, NON if any run yielded NONUNIQUE_VERIFIED, and UNK otherwise; no circuit has conflicting verdicts across runs. This reproduces the paper's Table 4 rows: Qwen3.5-27B 171 UNI + 24 NON + 91 UNK = 195 (68.18%); Qwen3.5-9B 172 UNI + 19 NON + 95 UNK = 191 (66.78%). `supplement/table4_qwen.csv` stores the paper aggregates for cross-checking, and the script checks the per-circuit counts against them.

**Table 5.** Group `per_circuit/external.csv` by frontend. Compare ConsAgent separately with Picus, ConsCS and flat CIVER. The pooled row uses the 622 individual outcomes.

**Figure 7.** The same 622 non-Circom circuits grouped by the six R1CS row-count bins, with resolution rates for ConsAgent and the three common baselines. The script checks the reported checkpoints: 505 circuits with at most 10,000 constraints (ConsAgent 461, ConsCS 394), 117 larger circuits (ConsAgent 70, ConsCS 11) and 39 circuits in the 100,001-1,000,000 bin (ConsAgent 24, Picus 4).

## Additional checks and reruns

- `python3 supplement/summarize.py` provides a separate arithmetic check from frequency tables and aggregates (same Table 2-5 values and Figure 7 aggregates).
- `python3 scripts/verify_evidence.py selftest` exercises the evidence checker on synthetic inputs. Checking a specific proof or counterexample requires the matching R1CS and evidence files.
- [Workflow commands](../scripts/README.md) cover full runs, ablations and baselines. Section 4.5 reports Ubuntu 24.04.5 LTS, two 96-core AMD EPYC 9654 processors, 1.5 TiB RAM, a nominal 1,800 seconds per circuit for ConsAgent and all baselines, and a 128 GiB maximum memory allocation per task. Local proofs require UNSAT under both cvc5 configurations (gb and split). The default model route is GPT-6.1-Sol (GPT) to DeepSeek-V4-Flash (Flash); GPT is used first and Flash takes over on safety refusals. Record model versions, sampling settings, budgets and retries when rerunning. Model responses can vary.
