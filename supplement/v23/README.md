# Per-circuit supplement

See the [paper guide](../../docs/REPRODUCTION.md) for the current table and figure numbering.

| File | Unit and contents |
|---|---|
| circom_diag.csv | 1,110 Circom circuits by six verifiers, with verdict and size bin |
| external.csv | 622 non-Circom circuits with frontend and four verdicts |
| model_matrix.csv | 286 circuits by six configurations (GPT, GPT -> Flash, Claude, Claude -> Flash, DeepSeek-V4-Flash, GLM-5.4). |
| qwen_matrix_286.csv | 286 circuits by the two open-source configurations (Qwen3.5-27B, Qwen3.5-9B). Each circuit is UNI if any Qwen run for that model yielded UNIQUE, NON if any run yielded NONUNIQUE_VERIFIED (no conflicts across runs), otherwise UNK; the paper Table 3 note states that Qwen results combine all runs per model. Paper aggregates for cross-checking are in [table3_qwen.csv](../table3_qwen.csv). |
| model_transitions.csv, model_agreement.csv | Transitions and agreement within the recorded configurations |
| table_A.csv, table_B.csv, table_C.csv | Paired comparisons, resource stops and candidate disagreements. Table C predates manual adjudication. |
| proof_stage.csv, witness_trace.csv, W1.csv, W2.csv | Supplementary branch diagnostics |
| external_groups.csv, external_sensitivity.csv, leave_one_repo_out.csv, concentration.csv | Group and sensitivity analyses |

NA denotes unavailable or unlinked fields in this snapshot. Use the separate [elapsed records](../elapsed.csv) for Figure 6 and [stage records](../rq2_stages_286.csv) for Table 2.
