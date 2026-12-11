# 图架构设计

本项目用 **LangGraph** 把维修 Agent 显式化为"节点 + 条件边"，并通过 **Checkpointer** 获得"保存现场 / 暂停 / 恢复"的有状态任务能力。

整个系统是**一张图** `build_main_graph`（`app/graph/builder.py`），所有节点都在同一张图里，由条件边决定一次请求实际执行哪些节点。`POST /api/agent/run` 是唯一入口，`route_entry` 依据 `request_intake` 的意图自动分流。

```text
START → request_intake → safety_gate → route_entry
   ├─ 危险请求  → safe_response        → END
   ├─ 信息不足  → ask_clarification    → END
   ├─ 正常咨询  → agent → route_after_agent
   │                    ├─ 有工具调用      → tool_node → agent（循环）
   │                    ├─ 建单意图信号    → apply_ticket_signal → retrieve_maintenance_docs（转审批）
   │                    └─ 没有工具调用    → verify_answer → route_final
   │                                          ├─ 无建单意图 → END
   │                                          └─ 带建单意图 → retrieve_maintenance_docs（转审批）
   └─ 工单请求  → retrieve_maintenance_docs → draft_maintenance_ticket → save_ticket_draft
                         → human_approval（interrupt 暂停）
                              ├─ 批准 → approve_ticket ─┐
                              └─ 拒绝 → reject_ticket  ─┴→ finalize → END
```

- 判断依据就是 `request_intake` 里的意图分类（`classify_intent`：危险 > 工单 > 咨询 > 信息不足）。
- 运行期只维护一个**超集状态** `MaintenanceState`，所有分支共用 `request_intake` / `safety_gate`。
- 咨询问题直接给出回答；命中工单意图时进入审批分支并在 `human_approval` 暂停。
- `/api/tasks` 通过 `force_intent=ticket_request` 强制走审批（不依赖问题措辞）。

## 混合意图："怎么办？同时帮我建工单"

`request_intake` 额外产出 `ticket_requested`（是否要建单）与 `wants_guidance`（是否在征询处置建议）：

- **纯工单**（要建单、但不问"怎么办"）：`route_entry → retrieve_maintenance_docs`，直接审批。
- **咨询+工单**（既有"怎么办"又要建单）：`route_entry → agent` **先答疑** → `verify_answer` 产出 `answer` → `route_final` 检测到 `ticket_requested` 后**转入审批分支暂停**。一次请求同时返回"答案 + 待审批工单"（`mode=answer_then_approval`）。
- **强制审批**（`/api/tasks`）：`force_intent=ticket_request`，跳过答疑直接审批。

## 咨询分支节点要点

- **agent 节点**把只读检索工具（+ 建单意图信号工具 `request_maintenance_ticket`）绑定到模型（`bind_tools`）。模型返回 `tool_calls` 时：若调用的是建单**信号**工具，则**不执行**，先经 `apply_ticket_signal` 把信号参数并入状态、再转审批分支；否则进入 `tool_node`。没有工具调用则进入 `verify_answer`。
- **tool_node** 使用 LangGraph 预置的 `ToolNode(READ_TOOLS)`，只执行只读检索工具，把结果以 `ToolMessage` 回填（写库绝不会在这里发生）。
- **verify_answer** 汇总工具证据（引用），套用安全兜底（维修类回答缺 LOTO 时自动追加），并给出 `verified` 标记。
- **route_after_agent** 同时承担 `max_steps` 上限保护，避免工具循环失控。

## 审批分支节点要点

```text
retrieve_maintenance_docs    RAG 检索维修资料
  └─ draft_maintenance_ticket  起草工单（结构化输出 / 启发式兜底）
       └─ save_ticket_draft     落库草稿 + 创建审批记录（唯一一次写库）
            └─ human_approval    interrupt() 暂停，等待人工审批
                 └─ route_after_approval
                      ├─ 批准 → approve_ticket ─┐
                      └─ 拒绝 → reject_ticket  ─┴→ finalize → END
```

- **save_ticket_draft 与 human_approval 分离**：草稿与审批记录只在 `save_ticket_draft` 创建一次；`human_approval` 只调用 `interrupt()`。因为 LangGraph 在恢复时会**重新执行调用 interrupt 的节点**，把有副作用的写库动作前置，避免重复创建。
- **暂停**：`graph.invoke(inputs, config)` 执行到 `interrupt()` 时返回，`graph.get_state(config).next` 非空表示"停在某个节点前"。
- **恢复**：外部提交审批决策后，应用 `Command(resume=decision)` 再 `invoke`，图从中断处继续，携带决策走到 `approve_ticket` / `reject_ticket` → `finalize`。

## 状态持久化

- 图以 `checkpointer` 编译（`app/persistence/checkpointer.py`），默认 `SqliteSaver`，库文件 `data/checkpoints.db`。
- `thread_id` 是任务的唯一标识：咨询用 `session_id`，审批任务用 `task-xxxx` / 调用方指定；启动与恢复使用同一张图、同一 `thread_id`。
- 同一 `thread_id` 再次 `invoke` 会**从上次状态继续**，消息历史（`messages` 通过 `add_messages` 归约）也随之累积。

## 分层职责

| 层 | 目录 | 职责 |
|---|---|---|
| 图 | `app/graph` | 状态、节点、路由、构建、编排入口（单图） |
| 持久化 | `app/persistence` | Checkpointer（执行现场）与业务库连接 |
| 领域 | `app/tickets`、`app/approval` | 工单与审批的领域模型、仓储、服务 |
| 安全 | `app/safety`、`app/security` | 安全规则、权限、审计 |
| 接口 | `app/api` | Agent / 任务 / 审批接口 |
