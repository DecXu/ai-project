# 图架构设计

本项目用 **LangGraph** 把维修 Agent 显式化为"节点 + 条件边"，并通过 **Checkpointer** 获得"保存现场 / 暂停 / 恢复"的有状态任务能力。

整个系统是**一张图** `build_main_graph`（`app/graph/builder.py`），所有节点都在同一张图里。`POST /api/agent/run` 是唯一入口。

> 重要设计原则（v2）：**进门前不预览、不预判意图**。意图由**单 Agent 节点**在运行期通过"直接给文本（咨询）"或"调用建单信号工具（建单）"来表达。路由分两段——`route_after_agent`（继续收集证据 / 收尾到 `verify_answer`）与 `route_after_verify`（收尾后决定是否转审批）。
>
> 另一条关键原则：**对话连续性与现场地址分离**。每次请求独立一条 thread（现场地址）；多轮记忆由按 `session_id` 维护的 transcript 显式搬运，不靠复用 thread。

```text
START → safety_gate → route_after_safety
   ├─ 危险/被拦截 → safe_response → END
   └─ 其余        → agent(ToolNode 循环) → route_after_agent
        ├─ 还有只读工具（未达 max_steps）→ tool_node → agent（循环）
        └─ 收尾（无工具/达上限）→ verify_answer（收集引用 + 安全兜底）
                                   └─ route_after_verify
                                        ├─ 本轮出现过建单信号 → apply_ticket_signal（转审批，先答疑再审批）
                                        └─ 否则 → END
  审批分支：apply_ticket_signal → retrieve_maintenance_docs → draft_maintenance_ticket
            → save_ticket_draft → human_approval（interrupt 暂停）
                 ├─ 批准 → approve_ticket ─┐
                 └─ 拒绝 → reject_ticket  ─┴→ finalize → END
```

- **安全硬闸是确定的**：`safety_gate` 用关键词/规则拦截危险表述，命中直接 `safe_response`，**绝不交给模型**。这是安全红线，不随意图判定方式的变更而变。
- **审批前必先产出建议**：所有非工具路径都先经 `verify_answer` 收尾，再由 `route_after_verify` 决定是否转审批——因此混合意图下"咨询建议（含引用/LOTO/verified）"在挂起审批前一定已就绪。
- `request_intake` 节点已移除：设备号/故障码在入口 `run_entry` 抽取后注入 `inputs`，图从 `START` 直接进入 `safety_gate`。
- 运行期只维护一个**超集状态** `MaintenanceState`，所有分支共用。

## 为什么不再"进门预分流"

旧版由 `request_intake` 用确定性规则 `classify_intent`（危险 > 工单 > 咨询 > 信息不足）在进门时判意图，并据此分流到咨询/审批分支。这带来两个问题：

1. **与 LLM 能力脱节**：意图本应由模型结合上下文判断，确定性关键词规则容易误判（如"帮我登记一下安排维修"不含"工单"却被判成咨询）。
2. **逼出"进门前的意图预览"**：因为审批任务要落在独立 `task-xxx` thread 上（避免 `interrupt` 暂停污染 `session` 现场），而 thread 必须在 `graph.invoke` 之前定死，于是只能在图外再用同一套规则预览一次意图——这就是 `_preview_intent` 的由来。

v2 把"意图判定"下沉到 Agent 节点，并**让 thread 归属与意图解耦**（见下），从而彻底去掉预览。

## 单 Agent 端到端决策

`agent` 节点把只读检索工具 + 建单意图信号工具 `request_maintenance_ticket` 绑定到模型（`bind_tools`）。System Prompt 明确规定两条互斥出口：

1. 咨询 → 直接给维修建议（含 LOTO 提示），结束；
2. 建单 → 调用 `request_maintenance_ticket` 登记建单意图（不直接建单），由系统转入审批。

于是"意图"就体现在模型的输出形态里：**调用了建单信号工具 = 工单；只给文本 = 咨询**。`route_after_agent` 先把本轮证据收集完并统一进入 `verify_answer` 收尾，`route_after_verify` 再结合"本轮是否出现过信号"决定是否转审批——信号不打断证据收集，收尾后再转审批。

## 混合意图："怎么办？同时帮我建工单"

Agent 可以在**同一条消息**里既输出建议文本、又调用建单信号工具（或先调检索、再在末条消息给出建议+信号）：

- `route_after_agent` 先把证据收集完，进入 `verify_answer` 完成引用收集、安全兜底与 `verified`；
- `route_after_verify` 检测到本轮出现过信号，转 `apply_ticket_signal` 进入审批并暂停；
- 回包 `mode=answer_then_approval`，一次请求同时返回"答案（含引用/LOTO）+ 待审批工单"——**建议在挂起审批之前就已完整产出**。

## 咨询分支节点要点

- **agent**：绑定只读检索工具（+ 建单信号工具）。有 `tool_calls` 时：还有只读工具（含"信号+检索"同消息）则进 `tool_node` 收集证据、回 Agent 继续；否则收尾。无 `tool_calls`（或达上限）则进 `verify_answer`。
- **tool_node**：`ToolNode(get_read_tools() + [get_ticket_signal_tool()])`，执行只读检索（信号工具为无副作用 ack），把结果以 `ToolMessage` 回填（写库绝不发生在这里）。
- **verify_answer**：取本轮最后一段有文本的 AI 消息为答案（**不排除带 tool_calls 的消息**，以保留"建议+信号"同消息的建议文本）；汇总**本轮**工具证据（引用，只取最后一条人类消息之后的 `ToolMessage`）；有建议文本时套用安全兜底（维修类缺 LOTO 自动追加）；给 `verified` 标记；意图兜底（本轮有信号→`ticket_request`，否则 `consultation`）。
- **route_after_agent** 承担"继续循环 / 收尾"与 `max_steps` 上限保护；**route_after_verify** 承担"收尾后是否转审批"。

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

- **save_ticket_draft 与 human_approval 分离**：草稿与审批记录只在 `save_ticket_draft` 创建一次；`human_approval` 只调用 `interrupt()`。因为 LangGraph 恢复时会**重新执行调用 interrupt 的节点**，把副作用前置可避免重复建单。
- **暂停/恢复**：执行到 `interrupt()` 返回，`get_state(config).next` 非空即表示停在前；外部提交决策后 `Command(resume=decision)` 继续。

## 状态持久化与"连续性 / 现场地址"职责分离

- 图以 `checkpointer` 编译（`app/persistence/checkpointer.py`），默认 `SqliteSaver`，库文件 `data/checkpoints.db`。
- **现场地址（thread_id）与对话连续性彻底分离**：
  - **现场地址**：每一次 `run_entry` 都生成**独立的新 thread**（`task-xxxx`），Checkpointer 只用它保存"这一次执行"的存档与暂停/恢复点，**绝不跨请求复用**。因此不存在"暂停态污染下一次请求"，也不需要为了选 thread 去预览意图。
  - **对话连续性**：由 `SessionMemoryService` 按 `session_id` 维护一条轻量问答 transcript（只存 user/assistant 文本）。进门时 `_build_messages` 把历史 transcript 显式拼进 `messages`，结束时把本轮问答 `append_turn` 回写。多轮记忆来自**这份显式搬运的历史**，而不是复用 thread。
  - 调用方若要继续/恢复某个具体现场，可显式传入 `thread_id`；否则每次都是全新 thread。
- 暂停/恢复的审批任务天然落在它自己那条 thread 上（启动时返回的 `thread_id` 即恢复句柄），彼此互不干扰。

### 为什么这样更干净

- **不变量**：thread = 现场地址 = "这一次执行"；session 记忆 = 对话连续性 = "这一整个会话"。两者维度不同，各自演进。
- **无悬空工具调用**：transcript 只保留问/答文本，回放给模型时不会出现"tool_calls 后没有 tool 结果"的非法历史。
- **system 提示每轮现建**：含本轮问题的安全上下文，避免旧轮过期的安全提示被复用。

## 分层职责

| 层 | 目录 | 职责 |
|---|---|---|
| 图 | `app/graph` | 状态、节点、路由、构建、编排入口（单图） |
| 持久化 | `app/persistence` | Checkpointer（执行现场）与业务库连接 |
| 领域 | `app/tickets`、`app/approval` | 工单与审批的领域模型、仓储、服务 |
| 安全 | `app/safety`、`app/security` | 安全规则、权限、审计 |
| 接口 | `app/api` | Agent / 任务 / 审批接口 |
