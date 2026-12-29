# Verification efficiency (Section 5.1.3, Figure 6)

At threshold t, count each circuit once per verifier if it has a UNI or NON verdict with elapsed time at most t seconds. Both panels use the same 1,110 Circom circuits as Table 2. The first panel shows 30 seconds and the second extends to 1,800 seconds.

Run `python3 scripts/make_tables_from_v23.py` from the repository root. The script checks each circuit, verifier and verdict against the Table 2 records and compares the six cumulative series with [the plotted checkpoints](../supplement/figure6.csv).

[Elapsed times](../supplement/elapsed.csv) contain one row per circuit and verifier. Blank seconds indicate an unresolved case. Sort the nonblank times for each verifier to reconstruct the full step curve. SC abbreviates ScaleCirc.

## Interpreting the clock

The nominal budget was 1,800 seconds per circuit. Records span multiple batches and configurations, including retries and reruns with higher memory limits. Where several attempts exist, coverage includes a resolved verdict from any attempt. The plotted time is the wall time of the attempt supplying that verdict. It excludes time spent on other attempts. The curves measure coverage by elapsed time under this convention. They do not measure total compute or normalize for concurrency, CPU count or API cost.

Some later model experiments credit HTTP 429 waiting time back to the effective budget. This changes the stopping rule while recorded wall time still includes the wait. A separate replay of evidence is timed independently.

## Additional diagnostic

`python3 scripts/time_accounting.py supplement/timing_rq1_unique_branch.csv` summarizes the 679 proof-branch records by status and stop reason. This subset omits NON outcomes and baseline timings. Use `elapsed.csv` for Figure 6. The archival v23 tables retain NA for unavailable run metadata.
