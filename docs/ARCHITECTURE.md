# ConsAgent 系统架构（公开文档草稿）

ConsAgent 判定指定输入是否唯一确定指定输出。输入为 BN254 R1CS 原始约束、常量线、声明的输入线号与输出线号；输出为 `UNIQUE`、`NONUNIQUE_VERIFIED`、`UNKNOWN`（以及内部冲突状态 `EVIDENCE_CONFLICT`）。

## 1. 数据流

```
原始 R1CS + 声明输入/输出
        │
        ├─ 解析与索引（indexed_r1cs / canonical_r1cs / independent_r1cs）
        │
        ├─ 原生传播 + 结构推理 + 证明组合（unique 分支）
        │     ├─ 原生传播 / IR1–IR5：propagate / algebra / radix / bounded_split / canonical_pack
        │     ├─ 证明记录与复核：row_certificate / check_steps / replay
        │     ├─ Proof Agent：run / worker / model_feedback / slice_proof（cvc5 双查）
        │     └─ Evidence lane：evidence_lane / review_worker / full_decision（全电路查询）
        │
        ├─ Witness Agent（counterexample 分支）
        │     └─ counterexample_model / counterexample → 完整赋值对
        │         └─ Counterexample Checker：canonical_r1cs + independent_r1cs + checker
        │
        └─ Coordinator（portfolio / batch50 / bounded_run）
              ├─ 汇总两分支证据，处理截止、冲突与最终判定
              └─ 资源边界（cgroup v2 systemd unit）与并发调度
```

## 2. 证明分支（UNIQUE）

- **原生传播与结构推理**：从原始行建立等式状态，维护已证明唯一的变量集合 `K`。五类规则见 `MODULE-MAP.md`。每条推导都保存可复核记录（行号、系数、前提）。
- **Proof Agent**：模型选择目标 `q` 与支持行集 `S`；worker 构造两执行查询 `Q = Φ_S(w) ∧ Φ_S(w') ∧ 边界相等 ∧ q 不同`。`slice_proof.py` 用 cvc5 的 `gb` 配置求 UNSAT，核对查询摘要后再用 `split` 复查；两次 UNSAT 才接纳。SAT/UNKNOWN/超时都不改变状态。
- **证明组合**：行组合、有界分解、规范表示、幂链、符号与幅值等推导分别生成证明记录；合并时只接纳前提已满足的结论。
- **Evidence lane**：与模型分支并行，运行全电路/局部证据检查并把结果写入汇总。

## 3. 反例分支（NONUNIQUE）

- Witness Agent 以程序方式构造候选赋值对，提交后由 `checker.py` 校验：两份完整赋值满足全部原始行、常量线为 1、声明输入一致、至少一个声明输出不同。
- 校验由两套独立二进制读取与精确模运算实现：`canonical_r1cs.py` 与 `independent_r1cs.py`；二者结果都必须通过。
- 证据落盘为 `bundle.json`（文件哈希绑定）、`witnesses.json`、`result.json`、`circuit.r1cs`。

## 4. 汇总与判定

- `portfolio.py` 并行运行两条分支并汇总证据：只有核验通过的证据才能给出 `UNIQUE` / `NONUNIQUE_VERIFIED`；否则为 `UNKNOWN`。相互冲突的证据标记为 `EVIDENCE_CONFLICT`。
- `batch50.py` 负责多 case 调度与并发；`process_guard_v2/bounded_run.py` 通过 systemd user unit + cgroup v2 强制每 case 的内存、交换分区与墙钟上限。

## 5. 可信边界

- Lean 形式化（`lean/`）覆盖检查语义 `checkPair`、`pair_sound` 与最终判定 `verdict` / `consagent_sound`；它以解析器、输入输出映射、导入事实、求解器回答及证据绑定满足契约为前提。
- Python 实现、求解器（cvc5）与运行环境不在 Lean 证明范围内，需要独立核查。
- 结论语义边界：`UNKNOWN` 仅表示预算内证据不足；不证明电路对输入有解，也不验证功能规格；无有效赋值时全称唯一性命题真空成立。
