# Per-circuit supplement

See the [paper guide](../../docs/REPRODUCTION.md) for the current table and figure numbering.

| File | Unit and contents |
|---|---|
| circom_diag.csv | 1,110 Circom circuits by six verifiers, with verdict and size bin |
| external.csv | 622 non-Circom circuits with frontend and four verdicts |
| model_matrix.csv | 286 circuits by six configurations. The two Qwen configurations are available only as [paper totals](../table4_qwen.csv). |
| model_transitions.csv, model_agreement.csv | Transitions and agreement within the recorded configurations |
| table_A.csv, table_B.csv, table_C.csv | Paired comparisons, resource stops and candidate disagreements. Table C predates manual adjudication. |
| proof_stage.csv, witness_trace.csv, W1.csv, W2.csv | Supplementary branch diagnostics |
| external_groups.csv, external_sensitivity.csv, leave_one_repo_out.csv, concentration.csv | Group and sensitivity analyses |

NA denotes unavailable or unlinked fields in this snapshot. Use the separate [elapsed records](../elapsed.csv) for Figure 6 and [stage records](../rq2_stages_286.csv) for Table 3.
