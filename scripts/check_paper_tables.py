#!/usr/bin/env python3
"""Check Tables 1-5 and Figures 3, 5, 6 and 7. See docs/REPRODUCTION.md."""
from __future__ import annotations

import csv
import json
from bisect import bisect_right
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PER_CIRCUIT = ROOT / "supplement" / "per_circuit"
TOOLS = ["picus", "conscs", "civer", "scalecirc_picus", "scalecirc_conscs"]
RESOLVED = {"UNI", "NON", "unique", "nonunique"}


def read(path: Path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def pct(x: int, n: int) -> str:
    return f"{100 * x / n:.2f}%"


def table1(diag):
    by = defaultdict(dict)
    for row in diag:
        by[row["id"]][row["tool"]] = row["final_verdict"]
    n = len(by)
    ca = sum(v["consagent"] in RESOLVED for v in by.values())
    def gains(base):
        return (ca-base, pct(ca-base,base)) if base else ("-", "-")
    print("Table 2: verification results on 1,110 Circom circuits (verifier, UNI, NON, UNK, resolved, RR, net, relative gain)")
    for tool in TOOLS + ["consagent"]:
        counts = Counter(by[c].get(tool, "UNK") for c in by)
        u, v = counts.get("UNI", 0), counts.get("NON", 0)
        print(tool, u, v, n - u - v, u + v, pct(u + v, n), *(gains(u+v) if tool != "consagent" else ("-", "-")))
    resolved = sum(any(v[t] in RESOLVED for t in TOOLS) for v in by.values())
    print("Baseline union", "-", "-", n-resolved, resolved, pct(resolved,n), *gains(resolved))
    print("Figure 3: exact intersections (resolved by these tools only)")
    groups = Counter(tuple(t for t in ["consagent"] + TOOLS if v[t] in RESOLVED)
                     for v in by.values())
    for group, count in groups.most_common():
        print(count, *group if group else ["none"])



def table2(stages):
    print("Table 3: component contributions on 286 Circom circuits (branch, stage, UNI, NON, UNK, resolved, RR, added, relative gain)")
    unique_rows = [
        ("native", lambda r: r["native"] == "1"),
        ("+structural", lambda r: r["native"] != "1" and r["stage2"] == "1"),
        ("+propagation", lambda r: r["stage2"] != "1" and r["no_model_unique"] == "1"),
        ("+proof agent", lambda r: r["no_model_unique"] != "1" and r["model_unique"] == "1"),
    ]
    nonunique_rows = [
        ("no model", lambda r: r["no_model_cex"] == "2"),
        ("+single response", lambda r: r["oneshot"] == "2"),
        ("+full interaction", lambda r: r["full"] == "2"),
    ]
    for branch, steps in [('Proof', unique_rows), ('Witness', nonunique_rows)]:
        remaining = stages[:]
        for name, pred in steps:
            prev = len(stages) - len(remaining)
            remaining = [r for r in remaining if not pred(r)]
            total = len(stages) - len(remaining)
            gain = total - prev
            print(branch, name, total if branch == 'Proof' else 0,
                  total if branch == 'Witness' else 0, len(remaining),
                  total, pct(total, len(stages)), gain if prev else '-',
                  pct(gain, prev) if prev else '-')


def table3(model_rows, qwen_rows):
    print("Table 4: verification results by large language model configuration (configuration, U, N, unresolved, resolved, RR)")
    display = {"gpt_pure": "GPT", "gpt_flash": "GPT -> Flash", "claude_5_5": "Claude",
               "claude_flash": "Claude -> Flash", "deepseek_flash": "DeepSeek-V4-Flash",
               "glm_5_4": "GLM-5.4"}
    configs = defaultdict(Counter)
    for row in model_rows:
        configs[row["config"]][row["status"]] += 1
    for key in ["gpt_flash", "claude_flash", "deepseek_flash", "claude_5_5", "gpt_pure", "glm_5_4"]:
        counts = configs[key]
        n = sum(counts.values())
        u, v = counts.get("UNI", 0), counts.get("NON", 0)
        print(display[key], u, v, n - u - v, u + v, pct(u + v, n))
    paper = {row["configuration"]: row for row in read(ROOT / "supplement/table4_qwen.csv")}
    for name, key in (("Qwen3.5-27B", "qwen27"), ("Qwen3.5-9B", "qwen9")):
        counts = Counter(row[key] for row in qwen_rows)
        n = sum(counts.values())
        u, v = counts.get("UNI", 0), counts.get("NON", 0)
        print(name, u, v, n - u - v, u + v, pct(u + v, n))
        if name in paper:
            ref = paper[name]
            if (int(ref["unique"]), int(ref["nonunique"]), int(ref["total"])) != (u, v, n):
                raise ValueError("Qwen row mismatch with paper aggregate: " + name)


def table5(external):
    print("Table 5: verification results by circuit frontend (n, Picus, ConsCS, CIVER [RR/pp/gain], UNI, NON, UNK, RR)")
    for name in sorted({r["frontend"] for r in external}) + ["All"]:
        rows = [r for r in external if name == "All" or r["frontend"] == name]
        n = len(rows)
        ca = Counter(r["CA_status"] for r in rows)
        resolved = ca["UNI"] + ca["NON"]
        metrics = []
        for col in ("Picus_status", "ConsCS_status", "CIVER_flat_status"):
            base = sum(r[col] in RESOLVED for r in rows)
            metrics.extend([pct(base,n), f"{100*(resolved-base)/n:+.2f}", pct(resolved-base,base)])
        print(name, n, *metrics, ca["UNI"], ca["NON"], ca["UNK"], pct(resolved,n))


def sizes(diag, external):
    bins = ["100","1000","10000","100000","1000000",">1000000"]
    tools = ["consagent"] + TOOLS
    print("Table 1: circuit size distribution (upper bound, Circom, non-Circom, total)")
    circom_counts, non_counts = [], []
    for b in bins:
        n = sum(r["tool"] == "consagent" and r["size_bin"] == b for r in diag)
        m = sum(r["size_bin"] == b for r in external)
        circom_counts.append(n); non_counts.append(m)
        print(b, n, m, n+m)
    if circom_counts != [363, 258, 256, 87, 88, 58] or non_counts != [312, 114, 79, 74, 39, 4]:
        raise ValueError("Table 1 size distribution mismatch")
    print("Figure 5: Circom RR by upper bound", *tools)
    for b in bins:
        rows = [r for r in diag if r["size_bin"] == b]
        counts = Counter(r["tool"] for r in rows if r["final_verdict"] in RESOLVED)
        print(b, *(pct(counts[t],len(rows)//len(tools)) for t in tools))
    print("Figure 7: non-Circom RR by upper bound (n, ConsAgent, Picus, ConsCS, CIVER)")
    for b in bins:
        rows = [r for r in external if r["size_bin"] == b]
        if not rows:
            continue
        rr = lambda col: sum(r[col] in RESOLVED for r in rows)
        print(b, len(rows), *(pct(rr(c), len(rows)) for c in
                              ("CA_status", "Picus_status", "ConsCS_status", "CIVER_flat_status")))
    small = [r for r in external if r["size_bin"] in ("100", "1000", "10000")]
    large = [r for r in external if r["size_bin"] not in ("100", "1000", "10000")]
    check = (len(small), sum(r["CA_status"] in RESOLVED for r in small),
             sum(r["ConsCS_status"] in RESOLVED for r in small),
             len(large), sum(r["CA_status"] in RESOLVED for r in large),
             sum(r["ConsCS_status"] in RESOLVED for r in large))
    if check != (505, 461, 394, 117, 70, 11):
        raise ValueError("Figure 7 checkpoint mismatch: " + str(check))


def efficiency(diag):
    expected = {(r["id"],r["tool"]):r["final_verdict"] for r in diag}
    times = defaultdict(list)
    for r in read(ROOT / "supplement/elapsed.csv"):
        tool = r["tool"].lower().replace("sc + ", "scalecirc_")
        verdict = expected.pop((r["case"],tool))
        if verdict != r["verdict"] or bool(r["seconds"]) != (verdict in RESOLVED):
            raise ValueError("Verdict or time mismatch")
        if r["seconds"]:
            times[r["tool"]].append(float(r["seconds"]))
    if expected:
        raise ValueError("Missing circuit/tool pairs")
    for values in times.values():
        values.sort()
    points = read(ROOT / "supplement/figure6.csv")
    print("Figure 6:", *points[0])
    for row in points:
        t = int(row.pop("seconds"))
        counts = [bisect_right(times[k],t) for k in row]
        if counts != list(map(int,row.values())):
            raise ValueError(f"Timing mismatch at {t}s")
        print(t,*counts)


def main() -> int:
    diag = read(PER_CIRCUIT / "circom_diag.csv")
    stages = read(ROOT / "supplement/rq2_stages_286.csv")
    models = read(PER_CIRCUIT / "model_matrix.csv")
    qwen = read(PER_CIRCUIT / "qwen_matrix_286.csv")
    external = read(PER_CIRCUIT / "external.csv")
    sample = set(json.loads((ROOT / "data/sample-286.json").read_text())["sample"])
    if len(sample) != 286 or Counter(r["case"] for r in stages) != Counter(sample):
        raise ValueError("RQ2 sample mismatch")
    if len(models) != 286*6 or any(Counter(r["id"] for r in models if r["config"] == k)
                                    != Counter(sample) for k in {r["config"] for r in models}):
        raise ValueError("Model sample mismatch")
    if len(qwen) != 286 or Counter(r["case"] for r in qwen) != Counter(sample):
        raise ValueError("Qwen model sample mismatch")
    if any(r[k] not in ("UNI", "NON", "UNK") for r in qwen for k in ("qwen27", "qwen9")):
        raise ValueError("Invalid Qwen status")
    sizes(diag,external)
    table1(diag)
    table2(stages)
    table3(models, qwen)
    table5(external)
    efficiency(diag)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
