# 去标识扩展统计补充表（v23）

本目录中的 CSV 为去标识后的逐电路/逐配置统计表，case ID 使用冻结匿名 ID（`k####`），不包含仓库标识、电路二进制、赋值对或模型对话。

## 文件说明

| 文件 | 内容 |
|---|---|
| `circom_diag.csv` | 6,660 行 = 1,110 个 Circom 电路 × 6 个配置（5 基线 + ConsAgent）的冻结最终状态；`final_verdict` 取 `UNI`/`NON`/`UNK`；`wall_s`/`run_id` 等在公开版为 `NA` |
| `external.csv` | 622 个非 Circom 电路的逐例结果：前端、规模分箱、ConsAgent 状态、Picus/ConsCS/CIVER 原始状态、事后独立审计标记 |
| `model_matrix.csv` | 286 电路 × 6 个模型配置（`gpt_pure`、`gpt_flash`、`deepseek_flash`、`claude_5_5`、`claude_flash`、`glm_5_4`）的状态 |
| `model_transitions.csv` / `model_agreement.csv` | 模型配置间状态转移与一致性的汇总 |
| `table_A.csv` / `table_B.csv` / `table_C.csv` | 规模×基线的配对判定对照、未决/资源停止交叉、反向判定候选（`semantic_class=information_insufficient`） |
| `proof_stage.csv` / `witness_trace.csv` / `W1.csv` / `W2.csv` | 证明阶段账本、见证分支分组与路径分类（含 `NA` 字段说明见下） |
| `external_groups.csv` / `external_sensitivity.csv` / `leave_one_repo_out.csv` / `concentration.csv` | 前端/规模分组、零输入敏感性、留一仓库与集中度统计 |

## 缺失字段说明

- 公开版仅保留冻结的最终状态与 de-identified 派生统计；运行级字段（模型调用次数、执行次数、会话轨迹、逐 case 时间记录、部分停止原因、内存记录）在原始归档中部分缺失或未关联，统一记为 `NA`。
- `table_C.csv` 仅标出反向判定候选，未做人工语义裁决，统一归入 `information_insufficient`。
- 统计口径与论文 `Table 1-4` 的重算见 `supplement/summarize.py` 和 `scripts/make_tables_from_v23.py`；`rq2_stages_286.csv` 为 286 例 RQ2 阶段列的去标识版本。
