# Statistical supplement

Run `python summarize.py` with Python 3.8 or later. No third-party packages are needed.

The Circom file is a frequency table. Each row represents count circuits with identical recorded outcomes. Codes 0, 1, and 2 mean unresolved, unique, and nonunique, respectively. Blank ablation fields indicate circuits outside the matched subset. The five baseline columns contain reported verdicts. The workflow column contains the final ConsAgent result. For uniqueness, native, stage2, and no_model_unique denote initial propagation, the structural stage, and combined propagation. For nonuniqueness, no_model_cex and oneshot indicate available evidence without a model and with a single response. The script accumulates evidence separately within each branch.

The other files contain published aggregates. They support recalculating rates, totals, and differences, but cannot recover per-instance overlap across models. Frontend and size tables partition the same 622 cases. Do not pool them. The 286 Circom instances are already included in the 1,110.

The [paper guide](../docs/REPRODUCTION.md) describes the de-identified per-circuit records, Figure 6 timings and the per-circuit Qwen union records in `v23/qwen_matrix_286.csv` (paper Table 3 note: Qwen results combine all runs per model; aggregates in `table3_qwen.csv`). Raw witnesses and model logs are excluded.
