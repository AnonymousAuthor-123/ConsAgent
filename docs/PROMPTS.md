# 提示词与智能体协议

本目录 `prompts/` 存放两个智能体外层提示词（公开版本，已去敏）：

- `PROMPT.txt`：Proof Agent（unique 分支）任务提示：两执行语义、目标/行集选择、`try_slice`、`try_packing`、UNKNOWN/SAT 处理，以及“只做唯一性证明、不构造反例”的约束。
- `INDEXED_PROMPT.txt`：针对索引式大电路 worker 的补充提示。

确定性工具与状态由 worker 提供，不依赖提示词之外的隐式规则：
- `inspect` / `rows`：读取原始行与当前残余方程；
- `try_slice(target, rows)`：提交局部 cvc5 查询（`gb` 后 `split` 复查）；
- `try_packing(target, rule)`：对二进制打包/拆分结构（`canonical_bits` / `bounded_split`）提交证明；
- 反例分支：模型只通过工具提交候选赋值对，由独立 checker 核验（此分支代码先经安全审查再发布）。

模型请求协议参数记录在运行配置中：每 case 有效预算 1800s、`max_tokens=16000`、上下文超过阈值时刷新、429 退避及退款时钟、温度/采样参数。不同 provider 的错误与限流语义见 `sol_transport.py` 与 `qwen_clock.py`。

**版本提示**：`research/parallel_evidence_5f36d5b903f9/PROMPT.txt` 为 RQ1/RQ2 实验快照 `parallel_evidence_5f36d5b903f9` 使用的版本（sha256 `526864f7…`），与当前 `research/unique_deepseek_v1/PROMPT.txt` 一致；`release_new.json` 中的 `2adb589f…` 是 12-02 01:23 的早期候选版本，已被替换。
