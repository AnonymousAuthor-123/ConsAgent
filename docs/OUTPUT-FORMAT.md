# 输出与证据格式

## 1. 判定结果

| 结果 | 含义 | 证据 |
|---|---|---|
| `UNIQUE` | 所有声明输出均被证明唯一确定于声明输入 | 行证书 / 证明记录（`row-certificate.json` 或 release 对应的 proof 记录） |
| `NONUNIQUE_VERIFIED` | 存在两份完整赋值满足原始约束、声明输入一致、至少一个声明输出不同 | `bundle.json` 绑定的 `witnesses.json`、`result.json`、`circuit.r1cs` |
| `UNKNOWN` | 预算结束时证据不足 | 无 |
| `EVIDENCE_CONFLICT` | 两分支证据冲突（内部状态，最终需人工核查） | — |

## 2. 分支状态

| 字段 | 可能值 | 说明 |
|---|---|---|
| `stop_reason`（portfolio 汇总） | `TIMEOUT`、`branches_finished`、`WORKFLOW_ERROR`、`CANCELLED` | `TIMEOUT` 为预算到期；`branches_finished` 为分支提前结束但未得结论 |
| `unique_stop_reason` | `verified_all_declared_outputs`、`TIMEOUT`、`API_*`、`WORKFLOW_ERROR` | unique 分支内部停止原因 |
| `status`（`counterexample_model.py` 单分支） | `NONUNIQUE_VERIFIED`、`STOPPED`、`DEADLINE` | `DEADLINE` 表示预算耗尽且未提交经核验的反例；`STOPPED` 表示模型主动结束 |
| `error` | 字符串或 `null` | API/网络/工作流异常信息（已脱敏） |

## 3. 文件结构

### 3.1 NONUNIQUE 证据包（目录）

```
<case>/
  bundle.json      # 文件名 -> sha256 映射，至少含 witnesses.json、result.json、circuit.r1cs
  witnesses.json   # 两份完整赋值 [w1, w2]，长度 = 线数，w[0] = 1，所有值为 [0, p) 内整数
  result.json      # status / raw_sha256 / primary / independent / trust_boundary ...
  circuit.r1cs     # 原始 R1CS（也可由数据集按 raw_sha256 另行提供，使用 --raw）
```

`result.json` 关键字段：`status`、`raw_sha256`、`primary.checked_rows_per_witness`、`primary.same_inputs`、`primary.different_outputs`、`independent.rows_per_assignment`、`independent.same_inputs`、`independent.different_outputs`、`trust_boundary`。

复核命令：

```bash
python scripts/verify_evidence.py nv <bundle_dir> --raw <kXXXX.r1cs>
```

### 3.2 UNIQUE 行证书（`row-certificate.json`）

顶层键：`algebra`、`bounds`，可选 `propagation`、（少数电路）`curve_extension`。`algebra` 与 `bounds` 绑定 `id` 与 `sha256`（原始 R1CS 摘要），并记录初始已知线、别名、逐阶段事件和输出覆盖情况。

复核命令：

```bash
python scripts/verify_evidence.py unique <kXXXX.r1cs> <sha256> <row-certificate.json>
```

`curve_extension` 证书还需要对应的符号表文件（`*.sym.gz`，见 `verification/lib/research/unique_four/bindings.json`），这些文件按数据集资产单独发布。

### 3.3 运行级文件（release 对应）

- `stage.json` / `batch.json`：调度器身份与配置摘要（manifest/代码 hash）。
- `entry.json`：两分支并行入口与证据来源。
- `unique-proof.json` / `unique/result.json`：unique 分支回执摘要。
- `model/result.json`、`provider-events.jsonl`：反例分支结果与模型请求事件（日志不随公开包发布）。
- `evidence/`：evidence lane 与全电路查询的记录。

## 4. 复核 CLI 自测

```bash
python scripts/verify_evidence.py selftest
```

自测使用 `canonical_r1cs.write_control` 生成合成非唯一电路，不依赖第三方数据。
