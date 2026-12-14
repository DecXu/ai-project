# 工具与节点设计

## 一、工具与建单意图信号（`app/tools`）

工具用 `@tool(args_schema=...)` 定义，参数由 Pydantic 约束，docstring 即工具描述。

| 工具 | 作用 | 是否绑定给对话 agent |
|---|---|---|
| `get_equipment_profile` | 查询设备台账（名称/状态/常见故障码/关联文档） | 是（只读） |
| `lookup_fault_code` | 查询设备某故障码含义与处理依据 | 是（只读） |
| `search_maintenance_docs` | 检索维修手册/操作手册/SOP/故障码/FAQ | 是（只读） |
| `request_maintenance_ticket` | **建单意图信号**：只登记"用户想建单"，不建单 | 是（统一入口） |

### 为什么建单不做成一个被自由调用的 tool

建单是"有副作用 + 需人工审批（HITL）"的业务流程。"暂停 / 保存现场 / 恢复"只能由 graph 节点的 `interrupt()` 完成，普通 tool 无法表达。因此：

- 对话 agent 只绑定 `request_maintenance_ticket`（信号），**不存在**任何可直接落库的写库工具；
- agent 调用信号工具后：`route_after_agent` 只要本轮还有只读工具就先进 `tool_node` 收集证据、回 Agent 继续；收尾（无工具/超步数）时统一进 `verify_answer`，`route_after_verify` 再据"本轮是否出现过信号"决定是否转 `apply_ticket_signal`（并入设备号/故障码）进审批——保证"咨询建议（含引用/LOTO）在审批前先产出"。真正落库仍在审批分支的 `save_ticket_draft`；
- 真正的建单发生在审批分支的 `save_ticket_draft` 节点（一次），再经 `human_approval` 暂停等待审批。

这样：**意图识别交给 LLM，审批闸门不被绕过，且不会重复建单。**

工具只返回**带来源的证据片段**，不替模型编造结论；RAG 检索通过 `RagClient` 适配 `http` / `simulated` / `auto` 三种后端。

## 二、咨询图节点（`app/graph/nodes.py`）

| 节点 | 职责 | 主要输出字段 |
|---|---|---|
| `safety_gate` | 危险词筛查（确定性）；命中即写 `intent=dangerous` | `safety_flags`、`safety_blocked`、`safety_notes`、`intent` |
| `safe_response` | 安全边界回复 | `answer`、`safety_blocked` |
| `agent` | 绑定工具的模型调用，产生 `AIMessage`；**唯一决策点**（咨询给文本 / 建单调信号工具） | `messages`、`steps_used` |
| `verify_answer` | 取本轮末段有文本的 AI 消息为答案（含"建议+信号"同消息）、汇总**本轮**引用、套用安全兜底、标记是否验证、兜底写意图 | `answer`、`citations`、`verified`、`intent` |

## 三、审批图节点

| 节点 | 职责 | 主要输出字段 |
|---|---|---|
| `apply_ticket_signal` | 在 `verify_answer` 之后执行：把建单信号里携带的设备号/故障码并入状态，写 `intent=ticket_request`（答案/引用已就绪，不再提取） | `equipment_id`、`fault_code`、`intent`、`ticket_requested` |
| `retrieve_maintenance_docs` | 调用 `RagClient` 检索维修资料 | `retrieved_docs` |
| `draft_maintenance_ticket` | 结构化模型起草工单；失败则启发式兜底 | `ticket_draft` |
| `save_ticket_draft` | 落库草稿 + 创建审批记录 | `ticket_id`、`approval_id`、`approval_payload` |
| `human_approval` | `interrupt()` 暂停并等待人工决策 | `approval_decision`、`approval_status` |
| `approve_ticket` / `reject_ticket` | 更新工单状态 + 写审计 | `final_status` |
| `finalize` | 生成最终消息 | `final_message` |

> 审批的**单一真相源**：`ApprovalService.decide()` 只记录审批决策与审计，**不改工单状态**；工单状态由 `approve_ticket` / `reject_ticket` 节点在 resume 时落库。相同决策重复提交、已完成任务重复 resume 都保持幂等，便于重试。

## 四、关于 `interrupt` 的副作用处理

`human_approval` 在恢复时会被**重新执行**（LangGraph 的行为）。因此：

- 所有**有副作用**的写库动作（创建工单、创建审批记录）都放在其上游的 `save_ticket_draft` 节点，只执行一次；
- `human_approval` 内只调用 `interrupt(payload)` 并在恢复后返回决策，保证幂等。

## 五、结构化输出的启发式兜底

`draft_maintenance_ticket` 优先用 `with_structured_output(TicketDraft)` 生成工单；当模型不可用或输出不合法时，退化为**基于检索证据的启发式草稿**（标题、相关文档、疑似原因、LOTO 步骤均从证据与规则拼装）。这让审批工作流在离线环境也能跑通，也方便测试。
