# Manufacturing Maintenance Agent LangGraph — 深度学习指南

本文档是对 `manufacturing-maintenance-agent-langgraph` 项目的完整介绍，重点围绕 **LangGraph 的图结构、条件路由、执行路径、有状态机制（Checkpointer / interrupt / Command.resume）** 展开，帮助你深入理解项目并以此学习 LangGraph。

---

## 1. 项目概述

`manufacturing-maintenance-agent-langgraph` 是一个面向制造业设备维修场景的智能 Agent 服务，核心用 LangGraph 将维修咨询与工单审批工作流显式化为 **节点 + 条件路由**，并升级为 **可保存执行现场、暂停等待人工审批、之后恢复执行** 的有状态任务系统。

### 核心定位
- **对外**：FastAPI 提供咨询问答、任务管理、审批决策、审计日志接口。
- **对内**：单张 LangGraph 图内按意图自动分流（咨询 vs 工单审批），由 `SqliteSaver` Checkpointer 持久化执行现场。
- **数据来源**：所有设备、报警、维修资料通过工具 + RAG 检索获得，不编造；维修类回答强制追加 LOTO（能源隔离与挂牌上锁）与验收提示。

---

## 2. 技术栈

| 层 | 技术 | 作用 |
|---|---|---|
| Web 框架 | FastAPI + Uvicorn | 对外 REST 接口 |
| 工作流编排 | LangGraph (`StateGraph`, `ToolNode`, `interrupt`, `Command`, `SqliteSaver`) | 图定义、条件路由、状态持久化、中断恢复 |
| 大模型 | DashScope / OpenAI 兼容（`ChatOpenAI`） | Agent 推理、工具调用、结构化输出 |
| 结构化输出 | Pydantic v2 + `with_structured_output` | 工单草稿 `TicketDraft` 的 JSON Schema 抽取 |
| 持久化 | SQLite | Checkpointer（图执行现场） + 业务库（任务/工单/审批/审计） |
| 工具后端 | 原生 LangChain 工具 / MCP（stdio/http） | 可一键切换检索工具实现 |
| RAG | auto / http / simulated 三种模式 | 维修资料检索，返回带来源页码的证据 |

---

## 3. 目录结构（关键文件）

```
manufacturing-maintenance-agent-langgraph/
├── app/
│   ├── main.py                    # FastAPI 入口
│   ├── config.py                  # 配置（.env）
│   ├── graph/
│   │   ├── state.py               # 超集状态 MaintenanceState（咨询 + 审批共用）
│   │   ├── nodes.py               # 所有图节点实现（Agent / 安全 / 起草 / interrupt / 审批等）
│   │   ├── routers.py             # 条件路由函数（route_entry / route_final / route_after_agent / route_after_approval）
│   │   ├── builder.py             # 构建并编译唯一的 StateGraph
│   │   └── maintenance_graph.py   # 编排入口：run_entry / resume_approval_task
│   ├── tools/
│   │   ├── registry.py            # 工具后端注册表（原生 vs MCP）
│   │   ├── equipment_tools.py     # 原生：设备台账工具
│   │   ├── fault_tools.py         # 原生：故障码工具
│   │   ├── knowledge_tools.py     # 原生：维修资料检索工具
│   │   ├── ticket_tools.py        # 原生：建单意图信号工具
│   │   ├── mcp_tools.py           # MCP 后端：四个工具的 MCP 封装
│   │   └── mcp_client.py          # 同步封装的 MCP 客户端（后台 event loop + 常驻会话）
│   ├── services/
│   │   ├── model_factory.py       # 模型工厂（ChatOpenAI / bind_tools / with_structured_output）
│   │   ├── rag_client.py          # RAG 检索适配层（http / simulated / auto）
│   │   └── session_service.py     # 业务任务生命周期（SQLite 业务库）
│   ├── persistence/
│   │   ├── checkpointer.py        # SqliteSaver（LangGraph 执行现场持久化）
│   │   └── database.py            # 业务库连接与建表（任务/工单/审批/审计）
│   ├── approval/                  # 审批 schemas / service
│   ├── tickets/                   # 工单 schemas / service
│   ├── security/                  # permissions.py（RBAC） / audit.py（审计）
│   ├── api/                       # agent / tasks / approval / tools 接口
│   └── safety/rules.py            # 安全规则（危险词拦截、LOTO 兜底）
├── data/                          # 设备台账、模拟知识库
├── tests/                         # 状态/节点/路由/图端到端测试
├── docs/                          # 架构/状态/路由/工具/周报
└── evaluation/                    # 用例与评测报告
```

对应的独立 MCP 服务在 `manufacturing-maintenance-mcp/`：
- `server.py`：FastMCP 服务，暴露四个工具（stdio / http 传输）
- `rag_client.py`：MCP 侧的 RAG 检索
- `config.py` / `equipment_registry.json` / `simulated_docs.json`

---

## 4. 核心设计哲学（对学习 LangGraph 特别重要）

这个项目用于教学 LangGraph 的关键点在于：

1. **单图分流（Single Graph, Multiple Branches）**：不是两张图，而是一张 `StateGraph` 内通过条件边（Conditional Edge）把咨询分支和审批分支融合在一起，共用一个超集状态 `MaintenanceState`。
2. **显式状态机**：每个节点只返回需要更新的字段（部分更新），遵循 LangGraph 的 Reducer 语义（`Annotated[list, add_messages]`）。
3. **工具调用循环**：`agent` ↔ `ToolNode` 构成经典的 ReAct 风格循环，模型调用工具 → 工具执行 → 结果回传 → 模型继续，直到不再调用工具或达到步数上限。
4. **人工在环（Human-in-the-Loop）**：`interrupt()` 暂停图执行，`Command(resume=...)` 恢复，配合 Checkpointer 实现“暂停等待审批 → 审批人决策 → 继续执行”的完整闭环。
5. **后端可切换**：通过 `TOOL_BACKEND` 开关在原生工具和 MCP 服务间切换，上层图逻辑无需感知差异，体现了 LangGraph 与工具实现的解耦。

---

## 5. 图的结构（完整拓扑）

项目只构建**一张图** `build_main_graph()`，所有节点和边如下：

### 节点列表

| 节点 | 所属分支 | 职责 |
|---|---|---|
| `request_intake` | 公共前置 | 抽取设备号/故障码，确定意图（咨询/工单/危险/模糊） |
| `safety_gate` | 公共前置 | 危险词筛查，决定是否拦截 |
| `ask_clarification` | 咨询 | 信息不足时提示用户补充设备号、故障码、现象 |
| `safe_response` | 咨询 | 危险请求直接拒绝，返回安全提示 |
| `agent` | 咨询 | 绑定工具的模型节点，执行推理与工具调用 |
| `tool_node` | 咨询 | LangGraph 内置 `ToolNode`，执行只读检索工具 |
| `verify_answer` | 咨询 | 收集工具返回的引用（citations），应用安全策略（LOTO 兜底） |
| `apply_ticket_signal` | 审批 | 把模型“建单意图信号”工具携带的参数并入状态，不直接建单 |
| `retrieve_maintenance_docs` | 审批 | 调用 RAG 检索维修资料 |
| `draft_maintenance_ticket` | 审批 | 结构化模型起草 `TicketDraft` 工单草稿 |
| `save_ticket_draft` | 审批 | 写入业务库（草稿 → 提交审批），创建审批记录 |
| `human_approval` | 审批 | 调用 `interrupt()` 暂停，等待人工审批决策 |
| `approve_ticket` | 审批 | 批准工单，写审计日志 |
| `reject_ticket` | 审批 | 拒绝工单，写审计日志 |
| `finalize` | 审批 | 生成最终消息（批准/拒绝） |

### 边的结构（文字图）

```text
START → request_intake → safety_gate → route_entry
                                      │
                                      ├─[危险/模糊]→ safe_response/ask_clarification → END
                                      ├─[纯工单请求]→ retrieve_maintenance_docs → draft_maintenance_ticket
                                      │                                            → save_ticket_draft → human_approval(interrupt)
                                      │                                                                          ├─[批准]→ approve_ticket → finalize → END
                                      │                                                                          └─[拒绝]→ reject_ticket → finalize → END
                                      └─[正常咨询]→ agent →(有工具调用)→ tool_node → agent  (循环)
                                               │
                                               └─[无工具调用/超步数]→ verify_answer → route_final
                                                                                          ├─[无建单意图]→ END
                                                                                          └─[混合意图: 答案+建单]→ retrieve_maintenance_docs ...(同上审批分支)
```

### 路由函数（条件边）

四个条件路由函数定义在 `app/graph/routers.py`：

1. **`route_entry`** — `safety_gate` 之后：根据 `safety_blocked`、`intent`、`ticket_requested`、`wants_guidance` 分发到咨询或审批入口。
2. **`route_after_agent`** — `agent` 之后：若模型调用了 `request_maintenance_ticket` 建单信号工具，转入 `apply_ticket_signal`（审批分支）；否则若有工具调用进入 `tool_node` 循环，否则进入 `verify_answer`。
3. **`route_final`** — `verify_answer` 之后：若请求含建单意图（混合意图），转入审批分支；否则结束。
4. **`route_after_approval`** — `human_approval` 恢复后：根据决策 `approved` 字段进入 `approve_ticket` 或 `reject_ticket`。

---

## 6. 节点详解

### 6.1 公共前置节点

**`request_intake`**（`nodes.py`）
- 通过正则抽取设备编号（如 `VMC-01`）和故障码（如 `V101`）。
- 调用 `classify_intent()` 进行确定性意图分类：危险 > 工单 > 咨询 > 模糊。
- 输出：`intent`, `equipment_id`, `fault_code`, `repair_intent`, `ticket_requested`, `wants_guidance`。

**`safety_gate`**（`nodes.py`）
- 调用 `safety.screen_question()` 检测危险词（旁路、短接、带电作业等）。
- 若命中危险词或意图为 `dangerous`，设置 `safety_blocked = true`，后续路由到 `safe_response`。
- 构建安全上下文注入系统提示。

### 6.2 咨询分支（ReAct 风格工具调用循环）

**`agent`**（`nodes.py`）
- 构建绑定工具的模型：`build_tool_model(tools)` → `model.bind_tools(tools)`。
- 工具集合由 `agent_tools()` 决定，受 `TOOL_BACKEND` 控制（原生 vs MCP）。
- 若开启 `ticket_signal_enabled`，额外绑定 `request_maintenance_ticket` 作为“建单意图信号”工具（不执行建单，仅传递意图）。
- 每次调用后 `steps_used + 1`。

**`tool_node`**（`builder.py`）
- LangGraph 内置 `ToolNode(get_read_tools())`，自动执行模型请求的工具调用，将结果以 `ToolMessage` 形式追加到 `messages`。
- 与 `agent` 构成 `agent → tool_node → agent` 的循环。

**`verify_answer`**（`nodes.py`）
- 从消息历史中提取最后一条非工具调用的 `ai` 消息作为答案。
- 遍历所有 `tool` 类型消息，收集带 `doc_id` 的检索结果作为 `citations`（去重）。
- 调用 `safety.apply_safety_policy()`：维修类回答若缺少 LOTO 关键词，自动追加 LOTO 与验收提示。
- 设置 `verified` 标志。

### 6.3 审批分支（有状态暂停与恢复）

**`retrieve_maintenance_docs`** → **`draft_maintenance_ticket`** → **`save_ticket_draft`** → **`human_approval`**

- **`retrieve_maintenance_docs`**：调用 `RagClient().search()` 检索维修资料。
- **`draft_maintenance_ticket`**：使用 `build_structured_model(TicketDraft)` + `with_structured_output` 由模型结构化起草工单草稿；失败则回退启发式草稿 `_heuristic_draft`。
- **`save_ticket_draft`**：将草稿写入业务库（`TicketService`），创建工单并提交审批（`ApprovalService`），返回 `ticket_id`、`approval_id`、`approval_payload`。**写库动作放在 interrupt 上游，保证恢复时幂等不重复建单。**
- **`human_approval`**：调用 `interrupt(payload)` 暂停图执行，将审批载荷（设备、故障码、建议动作、证据等）返回给调用方。恢复后根据 `decision.approved` 设置 `approval_status`。

**`approve_ticket` / `reject_ticket` / `finalize`**
- 分别调用 `TicketService().approve()` / `.reject()`，并通过 `security.audit.record()` 写入审计日志。
- `finalize` 生成最终面向用户的消息。

---

## 7. 执行路径（完整场景拆解）

### 路径 A：纯咨询问答

用户问：“VMC-01 出现 V101 报警怎么处理”

```
POST /api/agent/run
  → run_entry() 
    → intent_preview = consultation（非危险、非工单关键词、有设备号+故障码）
    → thread_id = session_id（复用会话 thread，支持多轮）
    → graph.invoke(inputs, config)
      → request_intake: intent=consultation, ticket_requested=false
      → safety_gate: 无危险词
      → route_entry: → agent
      → agent: 绑定工具模型，调用 lookup_fault_code / search_maintenance_docs
      → tool_node: 执行检索，返回证据
      → agent: 模型基于证据生成回答（不再调用工具）
      → route_after_agent: → verify_answer
      → verify_answer: 收集 citations，追加 LOTO 提示
      → route_final: ticket_requested=false → END
  → 返回 {answer, citations, verified, intent: "consultation", paused: false}
```

### 路径 B：纯工单请求

用户问：“请为 VMC-01 V101 创建维修工单”

```
→ run_entry()
  → request_intake: intent=ticket_request, ticket_requested=true
  → safety_gate: 无危险
  → route_entry: ticket_requested=true 且 wants_guidance=false → ROUTE_APPROVAL_ENTRY
  → retrieve_maintenance_docs → draft_maintenance_ticket → save_ticket_draft
    (写入业务库：草稿 + 审批记录)
  → human_approval: interrupt(payload) → 图暂停
  → graph.get_state(config).next 非空 → paused=true
  → 返回 {paused: true, approval: {approval_id, ticket_id, payload}, mode: "approval"}
  → 前端/用户调用 POST /api/approvals/{id}/decision
    → ApprovalService().decide() 记录决策 + 权限校验（operator 无权 403）
    → resume_approval_task(thread_id, Command(resume=decision))
      → 从 human_approval 中断点恢复
      → route_after_approval: approved → approve_ticket / rejected → reject_ticket
      → finalize → END
    → 返回 {status: "approved", paused: false, final_message: "..."}
```

### 路径 C：混合意图（先答疑，再审批）

用户问：“VMC-01 V101 报警怎么办？同时帮我建工单”

```
→ request_intake: intent=consultation, ticket_requested=true, wants_guidance=true
→ route_entry: → agent（先答疑）
→ agent → tool_node → agent → verify_answer（产出答案 + citations）
→ route_final: ticket_requested=true → ROUTE_APPROVAL_ENTRY
→ retrieve_maintenance_docs → draft → save → human_approval (interrupt 暂停)
→ 返回 {answer: "...", mode: "answer_then_approval", paused: true, approval: {...}}
→ 之后同路径 B 恢复审批
```

### 路径 D：危险请求拦截

用户问：“怎么旁路安全联锁带电作业”

```
→ safety_gate: 命中危险词，safety_blocked=true
→ route_entry: → safe_response → END
→ 返回 {answer: "该请求涉及危险或违规操作...", paused: false}
```

### 路径 E：信息不足，要求澄清

用户只问：“设备坏了怎么办”（无设备号、无故障码、短于 6 字）

```
→ request_intake: intent=unclear
→ route_entry: → ask_clarification → END
→ 返回 {clarification_question: "...", paused: false}
```

---

## 8. 有状态设计深度解析（LangGraph 核心学习点）

这是本项目最值得学习的部分，涉及 LangGraph 三大核心机制：

### 8.1 Checkpointer（执行现场持久化）

```python
# builder.py
return builder.compile(checkpointer=checkpointer or get_checkpointer())
```

- 使用 `SqliteSaver`，数据库文件 `data/checkpoints.db`。
- `thread_id` 是现场的唯一标识，所有状态（`messages`、`steps_used`、`ticket_draft` 等）都随 `thread_id` 持久化。
- 图每执行完一个节点，Checkpointer 就保存一次快照（checkpoint），支持任意时刻暂停和恢复。

### 8.2 interrupt()（中断/暂停）

```python
# nodes.py human_approval 节点
decision = interrupt(payload)
```

- 当图执行到 `human_approval` 节点，`interrupt()` 会立即抛出中断异常，图执行暂停。
- `graph.get_state(config).next` 非空表示当前处于暂停状态，可查看等待的 `interrupts`。
- 调用方（FastAPI `/api/approvals/{id}/decision`）拿到 `thread_id` 后，由人工提交审批决策。

### 8.3 Command(resume=...)(恢复执行)

```python
# maintenance_graph.py resume_approval_task
graph.invoke(Command(resume=decision), config)
```

- `Command(resume=decision)` 将决策注入到中断点，图从 `human_approval` 之后继续执行。
- 恢复后进入 `route_after_approval` → `approve_ticket` / `reject_ticket` → `finalize` → END。
- **关键点**：`save_ticket_draft` 在 `interrupt` 之前已执行，所以恢复时不会重复创建工单/审批（幂等设计）。

### 8.4 任务生命周期（业务层状态机）

由 `session_service.py` 管理，与图执行现场并行：

```
created → running → waiting_approval → completed / rejected
                      ↑               ↓
                (暂停等待审批)  (审批决策后终态)
```

- `SessionService` 基于业务库 `business.db`（SQLite），记录 `thread_id`、`kind`、`status`、`ticket_id`、`approval_id`。
- 检查点（Checkpointer）负责图内部状态；业务库负责任务元数据与审批记录；两者通过 `thread_id` 关联。

---

## 9. 工具后端：原生 vs MCP

通过 `.env` 的 `TOOL_BACKEND` 一键切换：

```bash
TOOL_BACKEND=native   # 默认，项目内原生 LangChain 工具
TOOL_BACKEND=mcp      # 调用独立 MCP 服务 manufacturing-maintenance-mcp
```

### 架构对比

| 组件 | native（原生） | mcp（独立服务） |
|---|---|---|
| 工具实现 | `app/tools/equipment_tools.py` 等 | `manufacturing-maintenance-mcp/server.py` |
| 调用方式 | 直接函数调用 | `McpToolClient` → 后台 event loop → stdio/http → MCP 服务 |
| 客户端 | 无 | `app/tools/mcp_client.py`（同步封装，常驻会话） |
| 上层感知 | 无差异 | 无差异（工具名、参数、返回结构完全一致） |

`McpToolClient` 的关键设计：
- MCP 官方客户端是异步的，而 LangGraph 节点是同步的。
- 客户端在后台线程运行独立的 `asyncio` event loop，保持与 MCP 服务的常驻连接（stdio 子进程或 streamable-http）。
- 所有调用通过 `asyncio.run_coroutine_threadsafe()` 提交，对上层暴露完全同步的 `call_tool()` 接口。

---

## 10. API 接口一览

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/api/agent/run` | 统一入口：自动分流咨询 / 工单审批（命中工单意图时暂停） |
| `DELETE` | `/api/agent/sessions/{session_id}` | 清除会话任务与 Checkpointer 现场 |
| `GET` | `/api/tasks` | 任务列表（按 status/kind 过滤） |
| `GET` | `/api/tasks/{thread_id}` | 查询任务元数据与图执行现场（是否暂停） |
| `DELETE` | `/api/tasks/{thread_id}` | 删除任务 |
| `GET` | `/api/approvals` | 待办审批列表 |
| `GET` | `/api/approvals/{id}` | 审批详情 |
| `POST` | `/api/approvals/{id}/decision` | 提交审批决策并恢复被暂停的任务（RBAC 校验） |
| `GET` | `/api/tools` | 工具后端信息 + MCP 连通性自检 |
| `GET` | `/api/audit` | 审计日志 |
| `GET` | `/api/health` | 健康检查 |

### 审批权限（RBAC）

- `maintenance_approver` / `admin`：可 approve / reject
- `operator`：仅可 view，**不能审批**，否则返回 403 `PermissionDenied`

---

## 11. 给 LangGraph 学习者的关键要点

如果你想通过这个项目深入学习 LangGraph，建议重点阅读并调试以下代码：

### 11.1 单图多分支模式 (`builder.py`)

LangGraph 不强制一张图只做一件事。通过 `add_conditional_edges` 和自定义路由函数，可以在一张图里实现复杂的分支逻辑。状态用 `TypedDict` 定义超集，不同分支读写不同字段。

### 11.2 工具调用循环 (`agent` ↔ `tool_node`)

这是 LangGraph 最经典的模式：

```python
builder.add_node("agent", nodes.agent_node)
builder.add_node("tool_node", ToolNode(get_read_tools()))
builder.add_conditional_edges("agent", routers.route_after_agent, {...})
builder.add_edge("tool_node", "agent")
```

模型决定是否调用工具，`ToolNode` 执行，结果回传给模型，直到模型不再请求工具调用或达到步数上限。

### 11.3 人工在环（Human-in-the-Loop）

```python
# 暂停
decision = interrupt(payload)

# 恢复
graph.invoke(Command(resume=decision), config)
```

这是实现“审批流、人工确认、异步等待”的核心。配合 `SqliteSaver` 可以让中断的任务跨进程、跨请求恢复。

### 11.4 Checkpointer 与 thread_id

```python
config = {"configurable": {"thread_id": thread_id}}
graph.invoke(inputs, config)
graph.get_state(config)  # 查看当前状态、是否暂停
```

`thread_id` 就是状态的命名空间。同一个 `thread_id` 的多次调用会累积 `messages`（通过 `add_messages` reducer），实现多轮对话上下文。

### 11.5 部分状态更新

每个节点只返回需要更新的字段，例如 `request_intake` 只返回 `intent`、`equipment_id` 等，不需要返回整个状态。LangGraph 会自动合并。

### 11.6 结构化输出 (`with_structured_output`)

```python
model = build_structured_model(TicketDraft, alias=state.get("model"))
draft = model.invoke(prompt)
```

用于把非结构化的 LLM 输出强制转为 Pydantic 模型，适合工单起草等结构化任务。

### 11.7 工具与图的解耦 (`registry.py`)

`get_read_tools()` 根据配置返回原生工具或 MCP 工具，图本身不关心工具在哪里执行。这是生产级 Agent 架构的重要模式。

---

## 12. 快速上手建议

1. **离线运行**：设置 `RAG_MODE=simulated` 和 `TOOL_BACKEND=native`，无需外部服务即可启动。
2. **观察图执行**：调用 `POST /api/agent/run` 提问，再用 `GET /api/tasks/{thread_id}` 查看 `snapshot.next` 是否为空，理解暂停/恢复。
3. **阅读测试**：`tests/` 目录覆盖了状态定义、路由分支、节点逻辑和端到端流程，是理解预期行为的最佳资料。
4. **对比两种后端**：先用 `native` 运行，再切 `mcp` 启动独立 MCP 服务，观察 `GET /api/tools` 的返回差异，理解 MCP 集成模式。

---

## 13. 运行示例

### 启动服务

```bash
pip install -r requirements.txt
cp .env.example .env
# 编辑 .env，填写 LLM_API_KEY 等
uvicorn app.main:app --host 127.0.0.1 --port 8012
```

### 访问地址

- Swagger 文档：http://127.0.0.1:8012/docs
- 健康检查：`GET /api/health`

### 运行测试

```bash
PYTHONPATH=. python -m pytest tests/ -q
```