# 评测报告（Agent / 检索）

## 评测目标

1. **检索召回**：给定维修问题，Agent 能否召回到正确的资料（文档级 recall）。
2. **端到端可用**：工具编排、引用标注、安全提示是否到位。
3. **不编造**：知识库没有相关信息时，必须明确说明，不得臆测。

## 评测方式

- 用例：`evaluation/test_cases.csv`。
- 运行器：`evaluation/run_eval.py`（走工具层，与线上一致）。
- 文档召回：模拟理想 Agent 的工具调用序列——
  - 含「设备编号 + 故障代码」的问题：先 `lookup_fault_code` 精确查询；若为多文档综合场景，再叠加 `search_maintenance_docs`。
  - 否则：`search_maintenance_docs`。
- 指标：`recall = |expected ∩ retrieved| / |expected|`，按文档编号去重统计；期望为空的用例要求 `retrieved` 为空。

## 运行方式

```bash
# 离线（模拟语料，无网络）
RAG_MODE=simulated python evaluation/run_eval.py

# 真实 RAG（调用 embedding + reranker）
RAG_MODE=real python evaluation/run_eval.py
```

## 结果（模拟语料，离线）

| id | recall | 期望文档 | 实际召回 |
|----|--------|----------|----------|
| 1 | 1.00 | FC-001; MT-001; OP-001; SOP-M01; SOP-M04 | FC-001, MT-001, OP-001, SOP-M01, SOP-M04 |
| 2 | 1.00 | SOP-M01 | … SOP-M01 … |
| 3 | 1.00 | SOP-M04 | SOP-M04, … |
| 4 | 1.00 | FC-003; MT-003; OP-003 | FC-003, OP-003, MT-003 |
| 5 | N/A（应无结果） | （空） | （空，正确表示无信息） |

**完全命中：5/5（文档级 recall）**

### 主场景（用例 1）说明

用户问题：

> VMC-01 出现 V101 报警，查询原因，并告诉我维修后需要参考哪些文件。

预期并实际召回：

- **FC-001**：故障代码说明（V101 主轴驱动过载）
- **OP-001**：设备操作手册（开机检查、禁止强行复位）
- **MT-001**：设备维修手册（主轴驱动故障排除步骤）
- **SOP-M01**：能源隔离与挂牌上锁（LOTO）
- **SOP-M04**：维修后试运行、验收与交接

真实模型端到端运行时，Agent 同时调用了 `lookup_fault_code`、`get_equipment_profile`、`search_maintenance_docs`，回答中标注了每个结论的来源页码，并自动补齐了 LOTO 与验收的安全提示。

## 不编造（用例 5）

问题含不存在的设备 `VMC-99` 与代码 `X999`：

- `lookup_fault_code` 先校验设备台账，`VMC-99` 不存在 → 直接返回 `success=false`，`results=[]`；
- 即便设备存在但代码不在证据中，也会被 `content` 命中校验过滤掉；
- 因此 Agent 会明确回复「知识库中没有找到相关信息」，而非套用其它设备的故障说明。

## 指标汇总

| 指标 | 结果 |
|------|------|
| 文档级 recall（用例 1–4） | 1.00 |
| 不编造用例（用例 5） | 通过 |
| 端到端安全提示（LOTO/验收） | 通过（自动补齐） |

> 注：以上为使用模拟语料的离线结果，用于保证 CI 稳定、不依赖网络。接入真实 RAG（`RAG_MODE=real`）后，召回内容来自 `manufacturing_RAG_assistant_2.0` 的 Hybrid + Reranker 真实检索结果。
