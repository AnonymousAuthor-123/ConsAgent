# 模块与论文对应关系

> 路径均相对于本公开仓库根目录（`research/` 目录保持实验快照布局）。

| 论文位置 / 功能 | 模块 | 仓库路径 |
|---|---|---|
| §2 原始约束与线号 | R1CS 读取与索引 | `research/unique_deepseek_v1/indexed_r1cs.py`、`research/nonunique_closure_v1/canonical_r1cs.py`、`independent_r1cs.py` |
| §3.1 原生传播 | Native UCP | `research/unique_followup/propagate.py`、`research/unique_only_pilot_20261201/native_pass.py` |
| §3.1 五条 IR | IR1 行组合 / IR4 幂链 | `research/unique_only_pilot_20261201/algebra.py` |
| §3.1 | IR2 有界分解 | `research/unique_only_pilot_20261201/radix.py`、`research/unique_deepseek_v1/bounded_split.py` |
| §3.1 | IR3 规范表示 | `research/unique_deepseek_v1/canonical_pack.py` |
| §3.1 | IR5 符号与幅值 | `research/unique_followup/propagate.py` |
| §3.1 复核 | 步骤与证书复核 | `research/unique_followup/check_steps.py`、`research/unique_context_v1/row_certificate.py`、`research/unique_only_pilot_20261201/replay.py` |
| §3.2 证明状态与局部查询 | Proof Agent、状态维护 | `research/unique_deepseek_v1/run.py`、`worker.py`、`indexed_worker.py`、`model_feedback.py` |
| §3.2 局部 SMT | cvc5 双查 | `research/unique_deepseek_v1/slice_proof.py` |
| §3.2 全电路检查 | Evidence / full check | `research/unique_deepseek_v1/full_decision.py`、`evidence_lane.py`、`review_worker.py` |
| §3.3 完整赋值对核验 | Counterexample Checker | `research/nonunique_closure_v1/checker.py`（+ `canonical_r1cs.py`、`independent_r1cs.py`） |
| §3.3 反例搜索 | Witness Agent | `research/unique_deepseek_v1/counterexample_model.py`、`counterexample.py` |
| §3.4 分支汇总与判定 | Coordinator | `research/unique_deepseek_v1/portfolio.py`、`batch50.py`、`portfolio_remote.py` |
| 运行边界 | 资源 guard | `research/process_guard_v2/bounded_run.py` |
| LLM 传输与限流 | 模型接口 | `research/unique_deepseek_v1/sol_transport.py`、`request_fit.py`、`qwen_clock.py`、`tpm_bucket.py` |
| 提示词 | Proof / Witness Agent | `research/parallel_evidence_5f36d5b903f9/PROMPT.txt`、`research/parallel_evidence_5f36d5b903f9/INDEXED_PROMPT.txt` |
| §3.3–3.4 形式化 | Lean 工程 | `lean/`（`Soundness.lean`、`Trace.lean`、`Composition.lean`、`verify.py` 等） |
| 统计复核 | 统计脚本 | `outputs/issta-method/issta/supplement/summarize.py` |
