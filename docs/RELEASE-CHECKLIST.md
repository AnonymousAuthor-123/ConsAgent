# 发布前检查清单

## 1. 版本冻结（必须先做）

已核对：**`outputs/release_new.json` 是 2026-12-02 01:23 的早期候选清单，不是论文实验使用的最终快照**。该清单写出之后，主实验前代码继续修改，因此它与实验快照存在差异：

- RQ1/RQ2 主实验的代码快照已归档在数据包内：`data/rq4-export-20261206/rq1|rq2/code/parallel_evidence_5f36d5b903f9/`（24 个文件，`release.json` 的 `sha256=5f36d5b903f9…`，摘要自洽）以及 `parallel_evidence_basictools_noadvance_20261203/`（26 个文件，`sha256=b89b0095…`，消融用）。
- 与 `release_new.json` 相比，5f36 快照有 9 个文件不同（均在 12-02 01:23 之后修改）：`PARALLEL.md`、`PROMPT.txt`、`batch50.py`、`check_counterexample.py`、`counterexample_model.py`、`full_decision.py`、`portfolio.py`、`review_worker.py`、`run.py`；并新增 3 个文件：`nonunique_report.py`、`r1cs_helper.py`、`sol_transport.py`。例如 `PROMPT.txt` 从 `2adb589f…` 更新为 `526864f7…`（12-02 11:44），`portfolio.py`/`run.py` 在 12-03 16:04 更新。
- 当前 `research/unique_deepseek_v1/` 又比 5f36 更新（后续 RQ3/模型运行使用），每个运行目录的 `stage.json`/`release.json` 记录了各自使用的 release 摘要。
- 因此“论文实验版本”不是单份文件清单：RQ1/RQ2 主表对应 5f36（及 basictools_noadvance），RQ2/RQ3 的模型运行对应各阶段 release（如 `parallel_evidence_59a3e6e22df1`、`parallel_evidence_2831fb4fcf53`），Qwen 补跑使用 `parallel_evidence_2831fb4fcf53_pc`（仅增加 per-case 429 退款时钟补丁）。

操作：
- [ ] 以数据包中归档的 release 快照为准（优先 5f36 / basictools_noadvance），`release_new.json` 标记为历史候选、不再作为发布清单；
- [ ] 为每个公开 release 记录其 `release.json` 摘要与对应实验/RQ；
- [ ] 运行 `python scripts/make_manifest.py <public_dir>` 生成 `SHA256SUMS` 并把摘要写进发布说明；
- [ ] 确认公开包中不再引用“内部 research 版本”路径。

## 2. 去敏扫描

- [ ] 运行 `python scripts/anonymize_scan.py <public_dir>`，清零高危命中；
- [ ] 检查不得出现的模式：内部服务器地址、用户名/家目录、系统绝对路径（`<home>/...`、`<drive>:\...`）、credential 默认路径（`<credential-dir>/...`）、systemd unit 名、`DEEPSEEK_CREDENTIALS`/`SOL_CREDENTIALS` 路径、API key 形态、邮箱；
- [ ] 配置模板使用 `base_url`/`model` 占位符，`.env.example` 不包含真实值；
- [ ] 检查日志/JSON 中的 `provider-events.jsonl`、`requests.sqlite`、`events.jsonl` 是否被误打包。

## 3. 排除项

按 `EXCLUDE-LIST.md` 核对；特别确认以下内容没有进入公开包：
`research/rq4_full313_audit/`、`research/security-findings-*`、`outputs/security-findings-*`、`AUDIT-*.md`、`case-analysis-313.json`、`audit-verdicts-313.csv`、`rq4-importance-*`、`v7_status.json`、逐电路 raw 结果目录、论文源码与审稿材料、`.claude/`、`.uv-cache/`、`tmp/`、`run-*` 运行目录。

## 4. 安全审查

- [ ] 自动发现真实电路漏洞的模块（Witness Agent 的反例搜索、RQ4 审计/批量扫描脚本）单独进行安全审查与负责任披露评估；
- [ ] 公开包首版优先包含 proof/verifier 侧、CLI、合成 fixture；反例自动搜索能力在审查结论明确前不随包发布。

## 5. 许可与合规

- [ ] 选择项目许可证（待作者决定）并加入 `LICENSE`；
- [ ] 第三方声明：数据集上游仓库、依赖库（cvc5、Lean、Python 包、Rust crate、npm 包）与再分发条款；
- [ ] 原始电路未获再分发许可时，提供获取/编译脚本而非二进制。

## 6. 构建与测试

- [ ] `python scripts/verify_evidence.py selftest` 通过；
- [ ] 用 1 个公开 UNIQUE 证书 + 1 个公开 NV bundle 跑通 `verify_evidence.py`（原始电路用可公开的小样例）；
- [ ] `lean` 执行 `lake build` 与 `python verify.py` 通过；
- [ ] 新增/整理单元测试：parser、checker、五条 IR 复核、portfolio 冲突与超时语义、资源 guard；
- [ ] 关键依赖版本锁定并在文档中写明（Python、cvc5、Lean、Circom 编译器、node/cargo 依赖）。

## 7. 文档

- [ ] README 含安装、单 case 运行、批量运行、验证 CLI、输出格式、限制声明；
- [ ] Artifact Appendix：硬件、内存、耗时、预期输出、统计复现步骤；
- [ ] 结论语义边界说明（UNKNOWN、空真、不验证功能规格、EVIDENCE_CONFLICT）。


## 8. 本次公开仓库暂存状态（2026-12-28）

- 版本：`research/parallel_evidence_5f36d5b903f9/` 为 RQ1/RQ2 主实验快照（24 文件 + `release.json`）；`research/parallel_evidence_basictools_noadvance_20261203/` 为消融变体；其余模块取自同一时期的研究目录（与服务器快照哈希一致）。
- 去敏补丁：公开副本仅替换了内部路径/凭据默认值（`research/PUBLIC-PATH-PATCHES.json` 记录修改前后的 SHA-256；原始 `release.json` 哈希对应修改前内部副本）。
- 已加入：完整 agent/coordinator 代码与 prompts、Lean 工程、verifier CLI、基线适配脚本、官方统计补充 + v23 去标识逐电路补充、RQ2 阶段表、时间统计 CSV 与脚本、样本清单。
- 已运行：`verify_evidence.py selftest`、真实 k0018 UNIQUE 证书与 k0048 NV bundle 复核、`supplement/summarize.py`、`scripts/make_tables_from_v23.py`（旧版表号，当前复算说明见 docs/REPRODUCTION.md）、`anonymize_scan.py`（high=0）、Python 全量语法编译。
- 仍需作者完成：选择 `LICENSE`；准备第三方工具（cvc5、Picus/Racket、ConsCS、CIVER）获取与版本说明；原始电路许可核查；图 6 若对应特定时间图，确认其字段口径与 `docs/TIMING.md` 一致。
