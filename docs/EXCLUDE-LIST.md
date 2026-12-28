# 不纳入开源范围的内容（排除清单）

以下为当前内部仓库中不得进入公开包的目录、文件与信息类型。

## 1. 漏洞审计与逐电路结果（内部）

- `research/rq4_full313_audit/`（313 例分类、重要性、复核表、`case-analysis-313.json`、`audit-verdicts-313.csv` 等）
- `research/security-findings-20261123/`、`research/security-findings-20261206/`、`outputs/security-findings-20261123/`、`outputs/security-findings-20261206/`
- 任意 `AUDIT-*.md`、`rq4-importance-*`、`audit-real-families-153.csv`、`nonunique313.csv` 等
- `data/rq4-export-20261206/` 中的逐电路结果与证据目录（统计汇总可按作者决定单独裁剪）
- 历史状态文件：`v7_status.json`、`v7_remaining.txt`、`done_*.txt`、`started_ids.txt` 等

## 2. 凭据与内部基础设施

- API Key、凭据文件（`~/.config/zk_qwen*.json`、`api_experiments/.secrets/`、`*credentials*.json`）
- 内部服务器地址（私有网段）、家目录与系统绝对路径（`<home>/...`）、SSH 配置、`*.pid`、systemd unit 名
- `provider-events.jsonl`、`events.jsonl`、`requests.sqlite`、模型原始对话与推理内容
- `.env` 真实值（只保留 `.env.example` 占位符）

## 3. 论文与审稿材料

- `outputs/issta-method/`（论文源码、PDF、图表源文件、审稿/修改记录）
- `outputs/paper-figures/`、`outputs/paper-slides/`、`outputs/academic-deck/`、`outputs/workflow_deck/`
- `IMPLEMENTATION_AUDIT_60.md`、`IMPLEMENTATION_QA.md`、`CORE_METHOD.md` 等内部核查文档（公开版另写，不直接复制）

## 4. 实验临时产物与历史版本

- `run-*`、`run-qwen*`、`run-cex*`、`run-queue-*`、`*.launch.log`、`*.log`
- `tmp/`、`.uv-cache/`、`.claude/`、`__pycache__/`、`.venv/`
- 模型/基线输出缓存、压缩包与临时导出（`outputs/*.zip`、未筛选的 `outputs/issta-results-tables/` 等）
- 第三方原始电路（未完成许可核查前）、`deps/`、`node_modules/`

## 5. 需先安全审查的模块

- `counterexample_model.py`、`counterexample.py` 中的自动反例搜索/提交逻辑
- 批量扫描与自动利用脚本（如 `run_cex_all.py`、`outputs/audit_nonunique_paths.py`、RQ4 审计脚本）
- 任何会向真实项目 GitHub 电路自动生成可触发输入的驱动脚本

以上模块在安全审查与披露评估完成前不随公开包发布；首版可发布协议说明、checker 与合成/公开样例。
