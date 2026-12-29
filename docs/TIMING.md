# Verification efficiency (Section 5.1.3, Figure 6)

Figure 6 is titled "Cumulative number of Circom circuits resolved by elapsed time". At threshold t, count each circuit once per verifier if it has a UNI or NON verdict with elapsed time at most t seconds. Both panels use the Table 1 cohort (n = 1,110 Circom circuits). The first panel shows 0-30 seconds and the second extends to the 1,800-second budget.

The nominal time limit was 1,800 seconds per circuit for ConsAgent and all baselines (Section 4.5). In the released records (`elapsed.csv`), each resolved circuit carries the elapsed time of the recorded run that supplied its verdict; unresolved circuits have blank seconds and remain in the UNK denominator. The underlying evaluation spans multiple batches and reruns (for example, memory-limit reruns); coverage includes a resolved verdict from any recorded run, while the plotted point uses the elapsed time recorded for that circuit's selected run. The curves measure coverage by elapsed time; they do not measure total compute and do not normalize for concurrency, CPU count, or API cost.

Run `python3 scripts/check_paper_tables.py` from the repository root. The script checks each circuit, verifier and verdict against the Table 2 records (`supplement/per_circuit/circom_diag.csv`) and compares the six cumulative series with `supplement/figure6.csv`.

`supplement/elapsed.csv` contains one row per circuit and verifier (`case,tool,verdict,seconds`). Blank seconds indicate an unresolved case. Sort the nonblank times for each verifier to reconstruct the full step curve. SC abbreviates ScaleCirc.

Note: some later language-model experiments (the Qwen runs summarized in Table 4) credit HTTP 429 waiting time back to the effective budget. That stopping rule does not enter the Figure 6 curves, which use the RQ1 Circom runs; recorded wall time still includes the wait. Replaying evidence is timed independently.

## Additional diagnostic

`python3 scripts/time_accounting.py supplement/timing_rq1_unique_branch.csv` summarizes the 679 proof-branch (UNI) records by status and stop reason. This subset omits NON outcomes and baseline timings. Use `elapsed.csv` for Figure 6. The per-circuit archive retains NA for unavailable run metadata.
