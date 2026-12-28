# 复现指南

本仓库区分三类可复现内容：统计重算、证据复核、系统运行/基线重跑。逐电路原始结果与模型日志不随包发布，因此统计重算与证据复核不依赖模型 API。

## 1. 统计重算（Tables 1–4、Figure 3 / Figure 6 按规模覆盖率）

```bash
(cd supplement && python summarize.py)      # 官方统计补充：表 1–4 与图 3
python scripts/make_tables_from_v23.py      # 去标识逐电路补充表：表 1–4（含表 2 的 overlap 列）
```

- 官方补充 `supplement/circom.csv`、`sizes.csv` 等为频数聚合表，足以重算全部论文表格数值；`sizes.csv` 对应 622 个外部电路按六个规模分组的覆盖率（即 Figure 6 "Coverage by size for external circuits"，旧稿中也称 Figure 3）。
- 扩展补充 `supplement/v23/` 提供去标识的逐电路/逐配置状态（`circom_diag.csv`、`model_matrix.csv`、`external.csv`），`rq2_stages_286.csv` 提供 286 例的 RQ2 阶段列；两者重算结果与论文数值一致（表 1：Picus 514/57、ConsCS 536/50、CIVER 422/0、SC+Picus 494/29、SC+ConsCS 562/48、并集 700、ConsAgent 679/313/992；表 2、3、4 同理）。
- 样本口径：`data/sample-1110.json`（1,110 帧）、`sample-286.json`（RQ2/RQ3 286）、`sample-268.json`（早期 268 cohort；与 286 交集 266）；哈希用于校验原始 `.r1cs`。

## 2. 证据复核（不需要 cvc5 / API）

```bash
python scripts/verify_evidence.py selftest
python scripts/verify_evidence.py unique k0018.r1cs 62747d89ea5867a9f9a6adf8e194f6987144f53cfda01b1bfd621a29c8b72a99 row-certificate.json
python scripts/verify_evidence.py nv <bundle_dir> --raw k0048.r1cs
```

原始 R1CS 需从数据集获取（见 `data/README.md`）并按 `data/sample-*.json` 的 `input_sha256` 校验。仓库内的符号表 `research/unique_four/*.sym.gz` 用于 curve-extension 行证书。

## 3. 时间统计

- 字段定义与预算口径见 `docs/TIMING.md`。
- `supplement/timing_rq1_unique_branch.csv` 含 679 个 UNIQUE 工作流结果的 `wall_seconds`；用 `python scripts/time_accounting.py supplement/timing_rq1_unique_branch.csv` 复算分组统计。
- 其他逐 case 时间字段保存在运行结果 JSON 中（`wall_seconds`/`seconds`）；`time_accounting.py <结果目录>` 可直接扫描汇总。

## 4. 运行系统与重跑实验

运行需要：Linux + systemd user units + cgroup v2、Python 3.12+、cvc5（`gb` 与 `split` 配置）、Picus/Racket 工具链（native 检查）以及模型 API 凭据。命令示例见 `scripts/README.md`，配置项包括：
- 全流程：`research/parallel_evidence_5f36d5b903f9/batch50.py --mode portfolio ...`（主实验快照；`basictools_noadvance_20261203` 为消融变体）；
- 消融开关：`--no-model`、`--no-rules`、`--model-driven`；阶段定义与表 2 的累计口径见 `supplement/rq2_stages_286.csv` 与 `README`；
- 反例单分支：`scripts/baselines/run_cex_all.py`；
- 基线：`scripts/baselines/{batch_tools.py,batch_conscs.py,frontend_six_runner.py}`（需自行准备第三方工具版本）。

模型调用不可复现：需记录模型版本、prompt 版本、采样参数、预算与运行时间；同一配置重复运行可能得到不同的 `UNKNOWN` 结果。
