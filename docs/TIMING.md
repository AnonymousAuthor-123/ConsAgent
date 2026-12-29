# Verification efficiency (Section 5.1.3, Figure 6)

At threshold t, count each circuit once per verifier if it has a UNI or NON verdict with elapsed time at most t seconds. Both panels use the Table 1 cohort (n = 1,110 Circom circuits). The first panel shows 0-30 seconds and the second extends to the 1,800-second budget.

Figure 6's caption defines the plotted quantity as "Time per selected run (seconds)" with "Earlier attempts excluded" over the Table 1 cohort. For each circuit, the elapsed time is that of the selected run that supplied the verdict in Table 2, excluding earlier attempts.

Run `python3 scripts/make_tables_from_v23.py` from the repository root. The script checks each circuit, verifier and verdict against the Table 2 records (`v23/circom_diag.csv`) and compares the six cumulative series with [the plotted checkpoints](../supplement/figure6.csv).

[Elapsed times](../supplement/elapsed.csv) contain one row per circuit and verifier (`case,tool,verdict,seconds`). Blank seconds indicate an unresolved case. Sort the nonblank times for each verifier to reconstruct the full step curve. SC abbreviates ScaleCirc.

## Interpreting the clock

The nominal time limit was 1,800 seconds per circuit for ConsAgent and all baselines (Section 4.5). The underlying records span multiple batches and reruns (for example, targeted reruns with larger memory limits); where several attempts exist, coverage includes a resolved verdict from any attempt, while the plotted elapsed time is the wall time of the selected run that supplied the Table 2 verdict, excluding earlier attempts. The curves measure coverage by elapsed time per selected run under this convention. They do not measure total compute and do not normalize for concurrency, CPU count, or API cost.

Some later model experiments (Qwen runs summarized in Table 4) credit HTTP 429 waiting time back to the effective budget. That stopping rule does not enter the Figure 6 curves, which use the RQ1 Circom runs; recorded wall time still includes the wait. A separate replay of evidence is timed independently.

## Additional diagnostic

`python3 scripts/time_accounting.py supplement/timing_rq1_unique_branch.csv` summarizes the 679 proof-branch (UNI) records by status and stop reason. This subset omits NON outcomes and baseline timings. Use `elapsed.csv` for Figure 6. The archival v23 tables retain NA for unavailable run metadata.
