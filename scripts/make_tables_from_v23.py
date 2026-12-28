#!/usr/bin/env python3
"""Recompute Tables 1-4 from the de-identified per-circuit supplement.

Inputs (relative to the repository root):
  supplement/v23/circom_diag.csv     per circuit x tool final verdicts (1110 x 6)
  supplement/v23/model_matrix.csv    per circuit x model configuration (286 x 6)
  supplement/v23/external.csv        per circuit x frontend and baseline verdicts (622)
  supplement/rq2_stages_286.csv      de-identified RQ2 stage columns (286)

The script prints the same numbers as the paper's statistical supplement
(supplement/summarize.py) and additionally reports the per-stage overlap
columns of Table 2 from per-circuit records.
"""
from __future__ import annotations

import csv
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V23 = ROOT / "supplement" / "v23"
TOOLS = ["picus", "conscs", "civer", "scalecirc_picus", "scalecirc_conscs"]
RESOLVED = {"UNI", "NON", "unique", "nonunique"}


def read(path: Path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def pct(x: int, n: int) -> str:
    return f"{100 * x / n:.1f}%"


def table1(diag):
    by = defaultdict(dict)
    for row in diag:
        by[row["id"]][row["tool"]] = row["final_verdict"]
    n = len(by)
    print("Table 1: configuration, U, N, unresolved, resolved, coverage")
    for tool in TOOLS + ["consagent"]:
        counts = Counter(by[c].get(tool, "UNK") for c in by)
        u, v = counts.get("UNI", 0), counts.get("NON", 0)
        print(tool, u, v, n - u - v, u + v, pct(u + v, n))
    union = Counter()
    for c, verdicts in by.items():
        hit = next((verdicts[t] for t in TOOLS if verdicts.get(t) in ("UNI", "NON")), "UNK")
        union[hit] += 1
    resolved = n - union["UNK"]
    print("five-baseline union resolved", resolved, pct(resolved, n))


def table2(stages, diag):
    verdicts = defaultdict(dict)
    for row in diag:
        verdicts[row["id"]][row["tool"]] = row["final_verdict"]
    by_id = {r["case"]: r for r in stages}

    def overlap(cases):
        picus = sum(1 for c in cases if verdicts[c].get("picus") == "UNI")
        conscs = sum(1 for c in cases if verdicts[c].get("conscs") == "UNI")
        any_base = sum(1 for c in cases if any(verdicts[c].get(t) == "UNI" for t in TOOLS))
        return picus, conscs, any_base

    print("Table 2: branch, stage, cumulative, new, overlap(Picus, ConsCS, any) [U only]")
    unique_rows = [
        ("native", lambda r: r["native"] == "1"),
        ("+structural", lambda r: r["native"] != "1" and r["stage2"] == "1"),
        ("+propagation", lambda r: r["stage2"] != "1" and r["no_model_unique"] == "1"),
        ("+proof agent", lambda r: r["no_model_unique"] != "1" and r["model_unique"] == "1"),
    ]
    total = 0
    remaining = list(by_id)
    for name, pred in unique_rows:
        new = [c for c in remaining if pred(by_id[c])]
        remaining = [c for c in remaining if not pred(by_id[c])]
        total += len(new)
        print("U", name, total, len(new), list(overlap(new)))
    nonunique_rows = [
        ("no model", lambda r: r["no_model_cex"] == "2"),
        ("+single response", lambda r: r["oneshot"] == "2"),
        ("+full interaction", lambda r: r["full"] == "2"),
    ]
    total = 0
    remaining = list(by_id)
    for name, pred in nonunique_rows:
        new = [c for c in remaining if pred(by_id[c])]
        remaining = [c for c in remaining if not pred(by_id[c])]
        total += len(new)
        print("N", name, total, len(new))


def table3(model_rows):
    print("Table 3: configuration, U, N, unresolved, resolved, coverage")
    display = {"gpt_pure": "GPT", "gpt_flash": "GPT + Flash", "claude_5_5": "Claude",
               "claude_flash": "Claude + Flash", "deepseek_flash": "DeepSeek-V4-Flash",
               "glm_5_4": "GLM-5.4"}
    configs = defaultdict(Counter)
    for row in model_rows:
        configs[row["config"]][row["status"]] += 1
    for key in ["gpt_pure", "gpt_flash", "claude_5_5", "claude_flash", "deepseek_flash", "glm_5_4"]:
        counts = configs[key]
        n = sum(counts.values())
        u, v = counts.get("UNI", 0), counts.get("NON", 0)
        print(display[key], u, v, n - u - v, u + v, pct(u + v, n))


def table4(external):
    print("Table 4: frontend, n, Picus, ConsCS, CIVER, Union, ConsAgent, delta(pp)")
    for frontend in sorted({r["frontend"] for r in external}) + ["TOTAL"]:
        rows = external if frontend == "TOTAL" else [r for r in external if r["frontend"] == frontend]
        n = len(rows)

        def res(key):
            return sum(1 for r in rows if r[key] in RESOLVED)

        union = sum(1 for r in rows if any(r[k] in RESOLVED for k in
                                            ("Picus_status", "ConsCS_status", "CIVER_flat_status")))
        ca = res("CA_status")
        print(frontend, n, res("Picus_status"), res("ConsCS_status"), res("CIVER_flat_status"),
              union, ca, f"{100 * (ca - union) / n:+.1f} pp")


def main() -> int:
    diag = read(V23 / "circom_diag.csv")
    stages = read(ROOT / "supplement" / "rq2_stages_286.csv")
    table1(diag)
    table2(stages, diag)
    table3(read(V23 / "model_matrix.csv"))
    table4(read(V23 / "external.csv"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
