# 双分支工作流

`batch50.py --mode portfolio` 读取含 `sample` 和 `input_sha256` 的冻结清单。每个样本从一开始就并行运行 UNIQUE 分支和独立的 NONUNIQUE 分支（完整查询、配对通道、模型反例支路），共享同一个 1800 秒截止时刻。不需要 first SAT、报告或计时器来启动；时钟从单例开始分析时起算。

## 独立检查从哪里开始

`evidence/entry.json` 绑定样本 ID 和原始文件 SHA-256。切片触发时还包含目标线、原始行号和回执引用。时钟触发时目标为空，行号是空列表。两种入口均可在没有模型说明、局部赋值或历史反例的情况下工作。

- `full_decision.py` 使用两份完整电路，共享全部声明输入，要求至少一个声明输出不同。切片提示仅影响行与输出的排列顺序。完整查询的状态、覆盖情况及摘要记录在 `evidence/full-result.json`。
- `evidence_lane.py` 监听本次样本的候选目录。若调用方有两份完整赋值，使用唯一文件名，将包含两个数组的 JSON 以重命名方式发布到目录。旧版双检查器验证全部原始行、相同声明输入和不同声明输出。通过时保存证据包，拒绝时记录原因并继续监听。

UNIQUE 分支没有报告工具，也没有 `finish_open` 或任何停止工具：它只继续传播和证明，直到 worker 证明全部声明输出或案件截止。独立反例支路从一开始并行运行，不需要来自 UNIQUE 的线索；`entry.sources` 只有 `parallel_start`。

## 全电路判定之后

并行入口不携带局部 SAT 的目标或行：`target` 为空、`rows` 为空，完整查询始终编码全部原始行和全部声明输出。

- `sat`：`full_decision.py` 用剩余时间发起一次单独的、启用模型的查询，解析出两份完整赋值候选。该候选先做本地行检查，再原子发布给旧版检查器；只有检查器通过才计入 `NONUNIQUE_VERIFIED`。模型查询不是对判定的二次投票，失败或超时不会把 `sat` 改成 `timeout`。
- `unknown` / `timeout`：不再原样重跑同一条查询。先把声明输出逐个隔离（最多 4 个，声明输出 target 优先），每个用较小的预算发起单输出、启用模型的查询；这是不同且通常更小的查询，`sat` 候选同样交给旧版检查器。
- `unsat`：不存在完整反例，配对通道按协议继续等到截止，但不会生成候选；主状态仍需 UNIQUE 分支的证明。

## 模型反例支路

`counterexample_model.py` 从 case 开始就在独立的 cgroup unit 中与 UNIQUE/完整查询并行运行（默认 4 GiB），不需要报告或切片触发。它只使用原始 R1CS 和声明输入/输出；与 full 查询分开计内存，full 查询 OOM 不会连带杀死模型支路。它通过 `deepseek-v4-flash` 的 chat/completions 工具循环工作，输出上限 16k：

- `info`、`rows`：查看边界和原始行；
- `diagnose`：先记录归因假设（输出线、决定性行/自由信号、机制）；在调用前 `submit` 会被拒绝；
- `artifact`：读取 scratch 中之前生成的脚本/候选；
- `python`：在 bwrap 隔离的 scratch 目录运行 Python，无网络。原始 R1CS 以只读方式挂载在 `/circuit.r1cs`，`/work/r1cs.py` 提供流式解析（header/rows/read_row/check），不再依赖 20 万行以内的 `rows.json`；
- `submit`：提交两份完整赋值，由旧版双检查器返回 `NONUNIQUE_VERIFIED` 或拒绝原因，并附带第一条违反行/残差或第一个输入不一致；
- `finish`：放弃并记录障碍。

`diagnose` 是假设，不是证据；`diagnosis.json` 只用于说明模型先归因再构造。HTTP 429/5xx 表示请求未被处理，做有限退避重试，不会重复计费；传输超时不重试，剩余时间由案件截止时刻决定。

模型负责的是**固定规则做不了的语义选择**：从稀疏局部信息决定如何构造完整见证、选择哪些自由信号和行。它不能生成或认证证据；只有 `submit` 触发的旧检查器通过才计入结果，找到的候选同时发布到检查器 inbox。

`model-check.json`、`model-lane/result.json` 和 `entry.json` 只记录候选来源，不能作为证据。`submit` 本身调用的是同一个旧版双检查器，并写入 `verify-NNN/bundle.json`；如果证据通道因 OOM 等故障在消费候选之前退出，`conclusions` 会校验模型支路的检查器回执（绑定原始 SHA、bundle 哈希和案件时间窗口）并采用它。

证据通道（完整查询 + 候选检查）默认 16 GiB。cvc5 没有内存上限选项，较难的唯一性查询可能把整个 unit OOM 掉；此时 portfolio 把工作者的提前退出视为基础设施失败，最多用新 unit 和新回执重启 3 次，而不是把 OOM 当作案件结论。第一次重启仍包含完整查询；之后的尝试改为 `--lane-only`，只保留候选检查，避免同一个内存爆炸再次杀死检查器。模型支路有独立的内存额度，不受该 unit 影响。

## 结果

样本的 `result.json` 分别保存 `status` 和 `full_check_status`。主状态 `UNIQUE` 要求 UNIQUE 工作者已证明全部声明输出，`NONUNIQUE_VERIFIED` 要求完整赋值通过验证。只有完整双赋值通过检查器才把主状态改成 `NONUNIQUE_VERIFIED`，全部声明输出证明唯一则为 `UNIQUE`；UNIQUE 没有中途退出的通道。有一方给出完整证据即可停止本样本的两个分支。如果同一原始电路上已提交的证据互相矛盾，保留回执并标为 `EVIDENCE_CONFLICT`。独立求解的 `sat` 或 `unsat` 单独统计；只有该判定时，主状态仍为 `UNKNOWN`。

批次的 `batch.json` 保存主状态计数和全电路求解计数。调度器给每个活动样本预留 UNIQUE worker、独立检查 worker 和控制器的内存额度。模型消费来自 UNIQUE 分支和 NONUNIQUE 反例支路；两条支路都共享同一个样本截止时刻。
