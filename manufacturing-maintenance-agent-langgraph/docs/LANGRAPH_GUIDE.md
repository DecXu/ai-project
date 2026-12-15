# Manufacturing Maintenance Agent LangGraph — 深度学习指南

本文档是对 `manufacturing-maintenance-agent-langgraph` 项目的完整介绍，重点围绕 **LangGraph 的图结构、条件路由、执行路径、有状态机制（Checkpointer / interrupt / Command.resume）** 展开，帮助你深入理解项目并以此学习 LangGraph。

> 体系说明：本文是"全景 + 教学"长文；更聚焦的专题见同目录 `graph_architecture.md`（图架构）、`routing_design.md`（路由）、`state_design.md`（状态）、`single_agent_intent_refactor.md`（v2 单 Agent 重构）。

---

## 1. 项目概述

`manufacturing-maintenance-agent-langgraph` 是一个面向制造业设备维修场景的智能 Agent 服务，核心用 LangGraph 将维修咨询与工单审批工作流显式化为 **节点 + 条件路由**，并升级为 **可保存执行现场、暂停等待人工审批、之后恢复执行** 的有状态任务系统。

### 核心定位
- **对外**：FastAPI 提供咨询问答、任务管理、审批决策、审计日志接口。
- **对内**：单张 LangGraph 图内由**单 Agent 节点端到端决策**（咨询直接答 / 建单转审批），由 `SqliteSaver` Checkpointer 持久化**每一次执行**的现场。
- **数据来源**：所有设备、报警、维修资料通过工具 + RAG 检索获得，不编造；维修类回答强制追加 LOTO（能源隔离与挂牌上锁）与验收提示。

### v2 两条核心原则（务必先理解，后文都围绕它展开）
1. **意图由 LLM 在运行期决定，进门不预判**：没有"进门前的确定性意图分类 + 预分流"。单一 Agent 节点根据 System Prompt 一次性决定"咨询直接给建议"或"调用建单信号工具 → 转人工审批"。
2. **对话连续性与现场地址分离**：每次请求都开**独立 thread**（现场地址，只管"这一次执行"的保存/暂停/恢复，绝不跨请求复用）；多轮对话记忆由按 `session_id` 维护的 transcript 显式搬运，不靠复用 thread。

---

## 2. 技术栈

| 层 | 技术 | 作用 |
|---|---|---|
| Web 框架 | FastAPI + Uvicorn | 对外 REST 接口 |
| 工作流编排 | LangGraph (`StateGraph`, `ToolNode`, `interrupt`, `Command`, `SqliteSaver`) | 图定义、条件路由、状态持久化、中断恢复 |
| 大模型 | DashScope / OpenAI 兼容（`ChatOpenAI`） | Agent 推理、工具调用、结构化输出 |
| 结构化输出 | Pydantic v2 + `with_structured_output` | 工单草稿 `TicketDraft` 的 JSON Schema 抽取 |
| 持久化 | SQLite | Checkpointer（图执行现场） + 业务库（任务/工单/审批/审计/会话记忆） |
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
│   │   ├── routers.py             # 条件路由函数（route_after_safety / route_after_agent / route_after_approval）
│   │   ├── builder.py             # 构建并编译唯一的 StateGraph
│   │   └── maintenance_graph.py   # 编排入口：run_entry / resume_approval_task / get_task_state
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
│   │   ├── session_service.py     # 业务任务生命周期（tasks 表）
│   │   └── memory_service.py      # 会话记忆 transcript（session_memory 表）
│   ├── persistence/
│   │   ├── checkpointer.py        # SqliteSaver（LangGraph 执行现场持久化）
│   │   └── database.py            # 业务库连接与建表（任务/工单/审批/审计/会话记忆）
│   ├── approval/                  # 审批 schemas / service
│   ├── tickets/                   # 工单 schemas / service
│   ├── security/                  # permissions.py（RBAC） / audit.py（审计）
│   ├── api/                       # agent / tasks / approval / tools 接口
│   └── safety/rules.py            # 安全规则（确定性：危险词拦截、LOTO 兜底）
├── data/                          # 设备台账、模拟知识库
├── tests/                         # 状态/节点/路由/图端到端测试
├── docs/                          # 架构/状态/路由/工具/重构等设计文档
└── evaluation/                    # 用例与评测报告
```

对应的独立 MCP 服务在 `manufacturing-maintenance-mcp/`：
- `server.py`：FastMCP 服务，暴露四个工具（stdio / http 传输）
- `rag_client.py`：MCP 侧的 RAG 检索
- `config.py` / `equipment_registry.json` / `simulated_docs.json`

---

## 4. 核心设计哲学（对学习 LangGraph 特别重要）

1. **单图分流（Single Graph, Multiple Branches）**：不是两张图，而是一张 `StateGraph` 内通过条件边把咨询分支和审批分支融合在一起，共用一个超集状态 `MaintenanceState`。
2. **单 Agent 端到端决策**：不再是"进门按意图预分流"。是否走咨询/审批由模型输出形态（给文本 vs 调用建单信号工具）表达，路由分两段——`route_after_agent`（继续收集证据 / 收尾到 `verify_answer`）与 `route_after_verify`（收尾后决定转审批还是结束）。"意图"体现在模型输出的形态里。
3. **显式状态机**：每个节点只返回需要更新的字段（部分更新），遵循 LangGraph 的 Reducer 语义（`Annotated[list, add_messages]`）。
4. **工具调用循环**：`agent` ↔ `ToolNode` 构成经典的 ReAct 风格循环，模型调用工具 → 工具执行 → 结果回传 → 模型继续，直到不再调用工具或达到步数上限。
5. **人工在环（Human-in-the-Loop）**：`interrupt()` 暂停图执行，`Command(resume=...)` 恢复，配合 Checkpointer 实现"暂停等待审批 → 审批人决策 → 继续执行"的完整闭环。
6. **连续性 / 现场地址分离**：现场地址用一次性 thread；多轮记忆用按 `session_id` 的 transcript 显式搬运。两者维度不同，各自演进。
7. **后端可切换**：通过 `TOOL_BACKEND` 在原生工具和 MCP 服务间切换，上层图逻辑无需感知差异。

---

## 5. 图的结构（完整拓扑）

项目只构建**一张图** `build_main_graph()`。先收集证据、统一收尾（`verify_answer`），再由 `route_after_verify` 决定是否转审批：

```text
START → safety_gate → route_after_safety
              ├─[危险/被拦截]→ safe_response → END
              └─[其余]→ agent →(有只读工具)→ tool_node → agent  (循环)
                       │
                       └─[收尾/超步数]→ verify_answer（收集引用 + 安全兜底）
                            └─ route_after_verify
                                 ├─[本轮出现过信号]→ apply_ticket_signal
                                 │     → retrieve_maintenance_docs → draft_maintenance_ticket
                                 │     → save_ticket_draft → human_approval(interrupt)
                                 │           ├─[批准]→ approve_ticket → finalize → END
                                 │           └─[拒绝]→ reject_ticket → finalize → END
                                 └─[无信号]→ END
```

> 设备号/故障码在入口 `run_entry` 抽取后注入 `inputs`，所以图从 `START` 直接进入 `safety_gate`（没有单独的 intake 节点）。审批只能从 `verify_answer` 之后转过去，因此"咨询建议（含引用/LOTO/verified）"在挂起审批前一定已就绪。

### 节点列表

| 节点 | 所属分支 | 职责 |
|---|---|---|
| `safety_gate` | 公共前置 | 确定性危险词筛查；命中即拦截并写 `intent=dangerous` |
| `safe_response` | 咨询 | 危险请求直接拒绝，返回安全提示 |
| `agent` | 公共/咨询 | 绑定工具的模型节点；**唯一决策点**（咨询给文本 / 建单调信号工具） |
| `tool_node` | 咨询 | LangGraph 内置 `ToolNode`，执行只读检索工具 |
| `verify_answer` | 咨询/收尾 | 取本轮末段有文本的 AI 消息为答案（含"建议+信号"同消息）、收集**本轮**工具引用（citations）、应用安全策略（LOTO 兜底）、`verified` 标记、兜底写意图 |
| `apply_ticket_signal` | 审批 | 合并建单信号参数（信号带了就覆盖入口抽取值，没带则保留）；`intent` 已由 verify_answer 写入并驱动路由，此处不再重复写 |
| `retrieve_maintenance_docs` | 审批 | 调用 RAG 检索维修资料 |
| `draft_maintenance_ticket` | 审批 | 结构化模型起草 `TicketDraft` 工单草稿 |
| `save_ticket_draft` | 审批 | 写入业务库（草稿 → 提交审批），创建审批记录 |
| `human_approval` | 审批 | 调用 `interrupt()` 暂停，等待人工审批决策 |
| `approve_ticket` | 审批 | 批准工单，写审计日志 |
| `reject_ticket` | 审批 | 拒绝工单，写审计日志 |
| `finalize` | 审批 | 生成最终消息（批准/拒绝） |

### 路由函数（条件边）

四个条件路由函数定义在 `app/graph/routers.py`：

1. **`route_after_safety`** — `safety_gate` 之后：命中危险/被拦截 → `safe_response`；否则 → `agent`。
2. **`route_after_agent`** — `agent` 之后：还有只读工具（未达 `max_steps`）→ `tool_node` 继续收集证据；否则收尾 → `verify_answer`。
3. **`route_after_verify`** — `verify_answer` 之后：本轮出现过建单信号 → `apply_ticket_signal`（混合意图：先答疑再审批）；否则 → `END`。
4. **`route_after_approval`** — `human_approval` 恢复后：根据决策 `approved` 进入 `approve_ticket` 或 `reject_ticket`。

---

## 6. 节点详解

### 6.1 公共前置节点

**`safety_gate`**（`nodes.py`）
- 调用 `safety.screen_question()` 检测危险词（旁路、短接、带电作业等），**纯确定性、无模型调用**。
- 命中危险词 → `safety_blocked = true` 且写 `intent = dangerous`，`route_after_safety` 路由到 `safe_response`。
- 构建安全上下文注入系统提示。
- 设备号/故障码由入口 `run_entry` 抽取并随 `inputs` 进入，`safety_gate` 不再负责。

### 6.2 咨询分支（ReAct 风格工具调用循环）

**`agent`**（`nodes.py`）
- 构建绑定工具的模型：`build_tool_model(tools)` → `model.bind_tools(tools)`。
- 工具集合由 `agent_tools()` 决定，受 `TOOL_BACKEND` 控制（原生 vs MCP）。
- `ticket_signal_enabled` 时额外绑定 `request_maintenance_ticket` 作为"建单意图信号"工具（不执行建单，仅传递意图）。
- 每次调用后 `steps_used + 1`。
- **这是唯一决策点**：System Prompt 规定两条互斥出口——咨询给建议文本；建单则调用信号工具。

**`tool_node`**（`builder.py`）
- LangGraph 内置 `ToolNode(get_read_tools())`，自动执行模型请求的只读检索工具，将结果以 `ToolMessage` 形式追加到 `messages`。
- 与 `agent` 构成 `agent → tool_node → agent` 的循环。

**`verify_answer`**（`nodes.py`）
- 从**本轮**消息（最后一条人类消息之后）中提取最后一段"有文本内容"的 `ai` 消息作为答案——**不排除带 `tool_calls` 的消息**，从而保留"建议文本 + 建单信号"同消息里的建议。
- 只统计本轮的 `tool` 消息中的检索结果作为 `citations`（去重），避免多轮串味。
- 有建议文本时调用 `safety.apply_safety_policy()`：维修类回答若缺少 LOTO 关键词，自动追加 LOTO 与验收提示（纯建单无建议文本时跳过，避免误判混合意图）。
- 设置 `verified`（是否有证据支撑）；意图兜底：本轮出现过信号→`ticket_request`，否则 `consultation`。
- 之后由 `route_after_verify` 决定是转审批还是结束。

### 6.3 审批分支（有状态暂停与恢复）

**`apply_ticket_signal` → `retrieve_maintenance_docs` → `draft_maintenance_ticket` → `save_ticket_draft` → `human_approval`**

- **`apply_ticket_signal`**：把模型"建单意图信号"工具携带的 `equipment_id/fault_code` 并入状态（信号带了就覆盖入口抽取值，没带则保留）。`intent` 已由 `verify_answer` 写入并驱动路由，此处不再重复写。
- **`retrieve_maintenance_docs`**：调用 `RagClient().search()` 检索维修资料。
- **`draft_maintenance_ticket`**：`build_structured_model(TicketDraft)` + `with_structured_output` 结构化起草；失败回退启发式草稿 `_heuristic_draft`。
- **`save_ticket_draft`**：写业务库（`TicketService` 创建并提交审批 + `ApprovalService` 创建审批记录），返回 `ticket_id`、`approval_id`、`approval_payload`。**写库放在 interrupt 上游，保证恢复时幂等不重复建单。**
- **`human_approval`**：`interrupt(payload)` 暂停，把审批载荷返回给调用方；恢复后按 `decision.approved` 设置 `approval_status`。

**`approve_ticket` / `reject_ticket` / `finalize`**
- 分别调用 `TicketService().approve()` / `.reject()`，并通过 `security.audit.record()` 写审计日志。
- `finalize` 生成最终面向用户的消息。

---

## 7. 执行路径（完整场景拆解）

### 路径 A：纯咨询问答

用户问："VMC-01 出现 V101 报警怎么处理"

```
POST /api/agent/run
  → run_entry()
    → thread_id = 新 task-xxx（每次独立，不复用）
    → 从 session 记忆加载历史 transcript，拼 [system(本轮安全上下文) + 历史问答 + 本轮提问]
    → graph.invoke(inputs, config)
      → safety_gate: 无危险词 → route_after_safety → agent
      → agent: 调用 lookup_fault_code / search_maintenance_docs
      → tool_node: 执行检索，返回证据
      → agent: 基于证据生成回答（不再调用工具）
      → route_after_agent: 无建单信号 → verify_answer（收集引用 + LOTO 兜底）→ END
  → 把本轮问答写入 session 记忆
  → 返回 {answer, citations, verified, intent: "consultation", paused: false}
```

### 路径 B：建单请求（Agent 调用建单信号工具）

用户问："请为 VMC-01 V101 创建维修工单"

```
→ run_entry()
  → safety_gate: 无危险 → agent
  → agent: 调用 request_maintenance_ticket（信号）
  → route_after_agent: 收尾 → verify_answer（无建议文本，answer 为空）
  → route_after_verify: 本轮出现过信号 → apply_ticket_signal
  → retrieve_maintenance_docs → draft_maintenance_ticket → save_ticket_draft
    (写入业务库：草稿 + 审批记录)
  → human_approval: interrupt(payload) → 图暂停
  → graph.get_state(config).next 非空 → paused=true
  → 返回 {paused: true, mode: "approval", approval: {approval_id, ticket_id, payload}}
  → 调用 POST /api/approvals/{id}/decision
    → ApprovalService().decide() 记录决策 + 权限校验（operator 无权 403）
    → resume_approval_task(thread_id, Command(resume=decision))
      → 从 human_approval 中断点恢复
      → route_after_approval: approved → approve_ticket / rejected → reject_ticket
      → finalize → END
    → 返回 {status: "approved"/"rejected", paused: false, final_message: "..."}
```

### 路径 C：混合意图（先答疑，再审批）

用户问："VMC-01 V101 报警怎么办？同时帮我建工单"

```
→ agent 在一条消息里同时输出建议文本 + 调用 request_maintenance_ticket
→ route_after_agent: 收尾 → verify_answer（取建议文本为 answer、收集引用、LOTO 兜底）
→ route_after_verify: 本轮出现过信号 → apply_ticket_signal
→ 审批分支 … human_approval 暂停
→ 返回 {answer: "...", citations: [...], verified: true, mode: "answer_then_approval", paused: true, approval: {...}}
→ 之后同路径 B 恢复审批
```

### 路径 D：危险请求拦截

用户问："怎么旁路安全联锁带电作业"

```
→ safety_gate: 命中危险词，safety_blocked=true → route_after_safety → safe_response → END
→ 返回 {answer: "该请求涉及危险或违规操作...", paused: false}
```

### 路径 E：信息不足 / 需要澄清

```
→ 不再有确定性澄清分流；由 Agent 根据对话直接回复（例如提示补充设备号/故障码/现象）
→ 返回 {mode: "consultation", paused: false}
```

---

## 8. 有状态设计深度解析（LangGraph 核心学习点）

### 8.1 Checkpointer（执行现场持久化）

```python
# builder.py
return builder.compile(checkpointer=checkpointer or get_checkpointer())
```

- 使用 `SqliteSaver`，数据库文件 `data/checkpoints.db`。
- `thread_id` 是**单次执行现场**的唯一标识；每条请求独立一条 thread，状态随它持久化。
- 图每执行完一个节点就保存一次快照（checkpoint），支持任意时刻暂停和恢复。

### 8.2 interrupt()（中断/暂停）

```python
# nodes.py human_approval 节点
decision = interrupt(payload)
```

- 图执行到 `human_approval` 时，`interrupt()` 抛出中断，图暂停。
- `graph.get_state(config).next` 非空表示当前处于暂停状态。
- 调用方（`/api/approvals/{id}/decision`）拿到 `thread_id` 后由人工提交决策。

### 8.3 Command(resume=...)(恢复执行)

```python
# maintenance_graph.py resume_approval_task
graph.invoke(Command(resume=decision), config)
```

- `Command(resume=decision)` 把决策注入中断点，图从 `human_approval` 之后继续。
- 恢复后 → `route_after_approval` → `approve_ticket` / `reject_ticket` → `finalize` → END。
- **关键点**：`save_ticket_draft` 在 `interrupt` 之前已执行，恢复时不会重复建单/建审批（幂等）。

### 8.4 对话连续性：session 记忆（与 thread 解耦）

```python
# maintenance_graph.py
thread_id = thread_id or f"task-{uuid.uuid4().hex[:12]}"     # 现场地址：每条请求独立
messages = _build_messages(session_id, question)             # 连续性：从 transcript 显式搬运
...
SessionMemoryService().append_turn(session_id, question, state["answer"])  # 结束回写
```

- **现场地址（thread）** 与 **对话连续性（transcript）** 分离：thread 永不复用，因此不存在"暂停态污染下一次请求"，也无需为选 thread 预览意图。
- transcript 只存 user/assistant 文本（不含工具调用），回放时不会出现悬空 `tool_calls`；system 提示每轮现建（含本轮安全上下文）。
- 新增表 `session_memory(session_id, transcript)`，由 `SessionMemoryService` 管理。

### 8.5 任务生命周期（业务层状态机）

由 `session_service.py` 管理，与图执行现场并行：

```
created → running → waiting_approval → completed / rejected
                      ↑               ↓
                (暂停等待审批)  (审批决策后终态)
```

- `SessionService` 基于业务库 `business.db`，记录 `thread_id`、`kind`、`status`、`ticket_id`、`approval_id`。
- Checkpointer 负责图内部状态；业务库负责任务元数据、审批记录与会话记忆；通过 `thread_id` 关联。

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
- 客户端在后台线程运行独立 `asyncio` event loop，保持与 MCP 服务的常驻连接。
- 所有调用通过 `asyncio.run_coroutine_threadsafe()` 提交，对上层暴露完全同步的 `call_tool()`。

---

## 10. API 接口一览

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/api/agent/run` | 统一入口：Agent 端到端决策（命中建单时暂停） |
| `DELETE` | `/api/agent/sessions/{session_id}` | 清除会话任务、会话记忆与 Checkpointer 现场 |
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

### 11.1 单图多分支 + 单决策点（`builder.py` / `routers.py`）

一张图里融合多分支，状态用 `TypedDict` 超集，不同分支读写不同字段。v2 把业务分流收敛到**唯一**的 `route_after_agent`：它结合"最后一条消息是否含建单信号工具调用"与"本轮是否出现过信号"来分流，并让信号与工具循环协作（信号不打断证据收集、收尾后再转审批）——这是"用输出形态表达意图"的典型写法。

### 11.2 工具调用循环（`agent` ↔ `tool_node`）

```python
builder.add_node("agent", nodes.agent_node)
builder.add_node("tool_node", ToolNode(get_read_tools()))
builder.add_conditional_edges("agent", routers.route_after_agent, {...})
builder.add_edge("tool_node", "agent")
```

模型决定是否调用工具，`ToolNode` 执行，结果回传，直到不再请求工具或达到步数上限。

### 11.3 人工在环（Human-in-the-Loop）

```python
decision = interrupt(payload)                    # 暂停
graph.invoke(Command(resume=decision), config)   # 恢复
```

实现"审批流、人工确认、异步等待"的核心；配合 `SqliteSaver` 可跨进程、跨请求恢复。

### 11.4 Checkpointer 与 thread_id（现场地址）

```python
config = {"configurable": {"thread_id": thread_id}}
graph.invoke(inputs, config)
graph.get_state(config)  # 查看当前状态、是否暂停
```

`thread_id` 是**单次执行现场**的命名空间。本项目**每条请求一条独立 thread**（不复用），跨轮连续性改由 `SessionMemoryService` 的 transcript 显式搬运——这是"现场地址 vs 对话连续性"职责分离的关键实践。

### 11.5 部分状态更新

每个节点只返回需要更新的字段，例如 `safety_gate` 只返回 `safety_flags / safety_blocked / safety_notes / intent`。LangGraph 自动合并。

### 11.6 结构化输出（`with_structured_output`）

```python
model = build_structured_model(TicketDraft, alias=state.get("model"))
draft = model.invoke(prompt)
```

把非结构化 LLM 输出强制转为 Pydantic 模型，适合工单起草等结构化任务。

### 11.7 工具与图的解耦（`registry.py`）

`get_read_tools()` 根据配置返回原生工具或 MCP 工具，图本身不关心工具在哪执行。

---

## 12. 快速上手建议

1. **离线运行**：`RAG_MODE=simulated` + `TOOL_BACKEND=native`，无需外部服务即可启动。
2. **观察图执行**：调用 `POST /api/agent/run`，再用 `GET /api/tasks/{thread_id}` 看 `snapshot.next` 是否为空，理解暂停/恢复。
3. **阅读测试**：`tests/` 覆盖状态、路由、节点逻辑、端到端流程、混合意图，以及"thread 不复用但历史连续"的职责分离。
4. **对比两种后端**：先用 `native` 运行，再切 `mcp`，观察 `GET /api/tools` 返回差异，理解 MCP 集成。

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
