# 状态设计

状态定义见 `app/graph/state.py`。整张图只有一个**超集状态** `MaintenanceState`（同时覆盖咨询分支与审批分支），使用 `TypedDict(total=False)`，节点只返回自己更新的字段（部分更新），未返回的字段保持不变。

## MaintenanceState（单图唯一状态）

| 字段 | 类型 | 说明 |
|---|---|---|
| `question` | str | 用户问题 |
| `session_id` / `thread_id` | str | `session_id` 用于会话记忆（transcript）；`thread_id` 为本次执行现场（每条请求独立，也是 Checkpointer 的 thread） |
| `user_id` | str | 调用者 |
| `model` / `max_steps` | str \| int | 模型别名与最大推理步数 |
| `ticket_signal_enabled` | bool | 是否给 agent 绑定建单意图信号工具 |
| `intent` | str | `consultation` / `ticket_request` / `dangerous`（**运行期由节点写入**：safety_gate 写 dangerous、verify_answer 兜底〔本轮有信号→ticket_request，否则 consultation〕、apply_ticket_signal 写 ticket_request；不再进门预览） |
| `equipment_id` / `fault_code` | str \| None | 入口 `run_entry` 抽取的设备号与故障码 |
| `ticket_requested` | bool | 是否含建单意图（由 `apply_ticket_signal` 在命中建单信号时置位） |
| `safety_flags` / `safety_blocked` / `safety_notes` | list / bool / list | 安全筛查结果 |
| `messages` | `Annotated[list[AnyMessage], add_messages]` | 对话消息，**带归约器** |
| `steps_used` | int | 模型调用次数（步数控制） |
| `citations` | list[dict] | 工具证据引用 |
| `answer` | str | 最终回答 |
| `verified` | bool | 是否有证据支撑 |
| `retrieved_docs` | list[dict] | RAG 检索到的证据（审批分支） |
| `ticket_draft` | dict | 工单草稿（dict 形式，便于持久化） |
| `ticket_id` / `approval_id` | int \| None | 落库后的工单与审批记录 ID |
| `approval_payload` | dict | 交给 `interrupt()` 的审批载荷 |
| `approval_decision` | dict | 恢复时从 `Command(resume=...)` 回填的决策 |
| `approval_status` | str | `approved` / `rejected` |
| `final_status` / `final_message` | str | 收尾结果 |

### 为什么 `messages` 用 `add_messages`

LangGraph 默认对同名字段做**覆盖**。`messages` 通过 `add_messages` 归约器实现**追加**语义：单次 `invoke` 时，外部传入的新消息会合并进该 thread 已有的列表。因为每条请求都开独立 thread，跨轮的连续性不靠 Checkpointer 累积，而是由 `SessionMemoryService` 按 `session_id` 维护的 transcript——`run_entry` 每轮都现建 `system`（带本轮安全上下文）、回放历史问答、再拼本轮提问。系统提示不是"只在首轮注入"，而是每轮按当前问题重新生成。

## 状态可序列化原则

- 状态里只放**可 JSON 序列化**的简单类型：消息用 LangChain `BaseMessage`（Checkpointer 自带序列化），工单草稿用 `dict`。
- 领域对象（`TicketDraft`、Pydantic 模型）在节点内校验后转 `model_dump()` 再写入状态，避免状态里混入不可序列化对象。
- 这样图状态才能被 `SqliteSaver` 持久化并在进程重启后恢复。
