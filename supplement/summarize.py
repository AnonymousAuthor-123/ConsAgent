"""Recompute the manuscript's aggregate comparisons using only Python 3."""
import csv
from pathlib import Path

def read(name):
    with Path(__file__).with_name(name + ".csv").open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))

def pct(x, n):
    return f"{100*x/n:.2f}%"

tools = "picus conscs civer scalecirc_picus scalecirc_conscs".split()
all_rows = read("circom")
subset = [r for r in all_rows if r["native"] != ""]
def count(rows, pred=lambda r: True):
    return sum(int(r["count"]) for r in rows if pred(r))

def any_base(r):
    return any(r[t] in ("1", "2") for t in tools)

n = count(all_rows)
assert (n, count(subset)) == (1110, 286)
print("Table 2: configuration, U, N, unresolved, resolved, RR")
for t in tools + ["workflow"]:
    u, v = (count(all_rows, lambda r: r[t] == k) for k in ("1", "2"))
    print(t, u, v, n-u-v, u+v, pct(u+v, n))
union = count(all_rows, any_base)
print("Union", union, pct(union, n))
for b in (False, True):
    print("Any baseline verdict", b, "by workflow status [0,1,2]",
          [count(all_rows, lambda r: any_base(r)==b and r["workflow"]==s) for s in "012"])
print("Opposite verdict from at least one baseline", count(all_rows, lambda r:
      r["workflow"] in "12" and any({r[t],r["workflow"]}=={"1","2"} for t in tools)))

print("Table 3: branch, stage, cumulative, new, overlap with Picus/ConsCS/any (U only)")
for verdict, stages in [("1", ["native","stage2","no_model_unique","workflow"]),
                         ("2", ["no_model_cex","oneshot","workflow"])]:
    remaining = subset[:]
    total = 0
    for stage in stages:
        new = [r for r in remaining if r[stage] == verdict]
        remaining = [r for r in remaining if r[stage] != verdict]
        total += count(new)
        overlap = [count(new, lambda r: r[t]=="1") for t in tools[:2]]
        overlap.append(count(new, lambda r: any(r[t]=="1" for t in tools)))
        print(verdict, stage, total, count(new), overlap if verdict=="1" else "")
    assert total == count(subset, lambda r: r["workflow"]==verdict)
print("Table 4: configuration, U, N, unresolved, resolved, RR")
for r in read("models") + read("table4_qwen"):
    n,u,v = (int(r[k]) for k in ("total","unique","nonunique"))
    print(r["configuration"],u,v,n-u-v,u+v,pct(u+v,n))
for name in ("frontends","sizes"):
    print("Table 5" if name=="frontends" else "Figure 7 (non-Circom size bins, aggregate)")
    rows = read(name)
    keys = list(rows[0])[1:]
    totals = [sum(int(r[k]) for r in rows) for k in keys]
    assert (totals[0],*totals[-2:]) == (622,450,531)
    rows.append(dict(zip(rows[0],["Total",*totals])))
    for r in rows:
        n,b,c = (int(r[k]) for k in ("total","union","consagent"))
        print(*r.values(),pct(b,n),pct(c,n),f"{100*(c-b)/n:+.2f} pp")
