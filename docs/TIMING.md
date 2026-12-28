# 时间统计口径与数据

## 实验预算与记录方式

- 主作业每个 case 的名义预算为 **1,800 秒**（例如 `batch50.py --seconds 1800`）；回退/重试和内存扩容 case 另计（见 RQ1/RQ2/RQ3 设置说明）。
- 每条结果记录中的 `wall_seconds` 是该 case 从进入到结束的墙钟时间（`run.py`/`portfolio.py` 写入 `result.json`；单分支 `counterexample_model.py` 使用 `finished_monotonic` 与启动时间，并写入 `turns`/`usage`）。
- 未决结果（`TIMEOUT`、资源失败、其他错误）**保留在评估分母中**；重试与已记录运行合并统计。覆盖率是固定样本上取得任一判定（UNIQUE / NONUNIQUE_VERIFIED）的比例。
- 时间不按 CPU 核数或并发归一化；不同配置（包括模型、回退、并发与重试）的比较是“该配置下达到的覆盖率”，不是等成本性能比较。
- 429 限流处理：后期实验加入了按 case 的 429 等待退款（`qwen_clock.py`），`wall_seconds` 仍为真实墙钟时间；`SKEW`/退款只影响有效预算，不改变已记录的墙钟统计。

## 本仓库提供的数据与脚本

- `supplement/timing_rq1_unique_branch.csv`：RQ1 中 679 个 `UNIQUE` 工作流结果的 `wall_seconds`（来自 unique 分支 `result.json`，字段：`case,status,stop_reason,wall_seconds`；case 为去标识 ID）。
- `scripts/time_accounting.py`：读取上述 CSV 或任意包含 `wall_seconds`（或 `seconds`）的结果 JSON 目录，输出按 `status/stop_reason` 分组的 n、中位数、p90、最大值：

```bash
python scripts/time_accounting.py supplement/timing_rq1_unique_branch.csv
# 或对归档结果目录：
python scripts/time_accounting.py <results_dir>
```

- 去标识补充表 `supplement/v23/circom_diag.csv` 与 `witness_trace.csv` 保留了 `wall_s`/`wall_median` 列，但公开的去标识版本将其置为 `NA`（与 `supplement/v23/README.md` 的说明一致）。逐 case 的完整时间字段保存在运行结果 JSON 中；如论文报告基于这些字段的时间图，可按上面的字段定义从归档结果复算，或使用本仓库脚本处理补充发布的记录 JSON。

## 与其他指标的区别

- `usage`/token 统计是模型账单口径，不是求解时间；
- 证据生成时间与核验时间不同：`verify_evidence.py` 的校验不调用求解器或模型，其耗时不属于原实验时间。
