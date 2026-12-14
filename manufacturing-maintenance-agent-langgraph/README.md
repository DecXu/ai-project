# Manufacturing Maintenance Agent LangGraph

一个面向制造业设备维修场景的智能 Agent 服务，基于 **LangGraph** 把工作流显式化为"节点 + 条件路由"，并升级为**可保存执行现场、暂停等待人工审批、之后恢复执行**的有状态任务系统。

- 对外：**FastAPI** 提供咨询问答、任务管理、审批、审计接口。
- 对内：单张 LangGraph 图内按意图自动分流（咨询 / 工单审批 / 混合），由 `SqliteSaver` Checkpointer 持久化执行现场。
- 所有设备、报警、维修资料信息都通过工具 + RAG 检索获得，工具只返回带来源的证据，不编造；维修类回答强制 LOTO 与验收提示。

> 📖 **深度学习文档**：详细的图结构、条件路由、执行路径、有状态机制（Checkpointer / interrupt / Command.resume）请参阅 [`docs/LANGRAPH_GUIDE.md`](docs/LANGRAPH_GUIDE.md)。

---

## 核心特性

- **统一入口**：`POST /api/agent/run` 同一入口接收问题，`request_intake` 判断意图后自动分流——咨询直接回答、工单请求自动进入审批并暂停，无需调用方区分接口。
- **单图分流**（一张图，多条分支）
  - 咨询分支：`request_intake → safety_gate → route_entry → (ask_clarification | safe_response | agent)`，`agent` 与 `ToolNode` 构成工具调用循环，`verify_answer` 汇总证据与安全兜底。
  - 工单审批分支（与咨询分支同一张图）：`retrieve_maintenance_docs → draft_maintenance_ticket → save_ticket_draft → human_approval →(批准/拒绝)→ finalize`。
  - 混合意图：先经 `agent` 答疑，`verify_answer` 之后再转入审批分支暂停，一次返回"答案 + 待审批工单"（`mode=answer_then_approval`）。
- **有状态任务系统**：用 Checkpointer + `interrupt()` / `Command(resume=...)` 实现暂停与恢复；任务生命周期 `created → running → waiting_approval → completed / rejected`。
- **工具与建单信号**：三个只读检索工具（`get_equipment_profile`、`lookup_fault_code`、`search_maintenance_docs`）绑定给 agent；另有一个"建单意图信号"工具 `request_maintenance_ticket`——agent 调用它**只表示用户想建单**，图据此路由进审批分支，**不直接建单**。真正的建单由审批分支的 `save_ticket_draft` 节点完成。
- **工具后端可切换（原生 / MCP）**：通过配置开关 `TOOL_BACKEND` 在「项目内原生工具」与「独立 MCP 服务（`manufacturing-maintenance-mcp`）」之间切换。两种后端的工具名称、参数与返回结构完全一致，路由 / `ToolNode` / 引用收集逻辑无需改动；`native` 为默认，`mcp` 时四个工具经 MCP 客户端远程调用。
- **RAG 检索适配**：`auto` / `http` / `simulated` 三种后端。
- **安全规则**：危险操作拦截、维修类回答自动追加 LOTO 与验收提示。
- **权限与审计**：审批按角色鉴权（`operator` 不能审批），关键动作写审计日志。

## 图的结构（完整拓扑）

项目只构建**一张图** `build_main_graph()`，所有节点和边如下：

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
| `retrieve_maintenance_docs` | 审批 | 调用 RAG 检索维修资料 |
| `draft_maintenance_ticket` | 审批 | 结构化模型起草 `TicketDraft` 工单草稿 |
| `save_ticket_draft` | 审批 | 写入业务库（草稿 → 提交审批），创建审批记录 |
| `human_approval` | 审批 | 调用 `interrupt()` 暂停，等待人工审批决策 |
| `approve_ticket` | 审批 | 批准工单，写审计日志 |
| `reject_ticket` | 审批 | 拒绝工单，写审计日志 |
| `finalize` | 审批 | 生成最终消息（批准/拒绝） |

### 路由函数（条件边）

四个条件路由函数定义在 `app/graph/routers.py`：

1. **`route_entry`** — `safety_gate` 之后：根据 `safety_blocked`、`intent`、`ticket_requested`、`wants_guidance` 分发到咨询或审批入口。
2. **`route_after_agent`** — `agent` 之后：若模型调用了 `request_maintenance_ticket` 建单信号工具，转入审批分支；否则若有工具调用进入 `tool_node` 循环，否则进入 `verify_answer`。
3. **`route_final`** — `verify_answer` 之后：若请求含建单意图（混合意图），转入审批分支；否则结束。
4. **`route_after_approval`** — `human_approval` 恢复后：根据决策 `approved` 字段进入 `approve_ticket` 或 `reject_ticket`。

## 执行路径（完整场景拆解）

### 路径 A：纯咨询问答

用户问："VMC-01 出现 V101 报警怎么处理"

```
POST /api/agent/run
  → request_intake: intent=consultation, ticket_requested=false
  → safety_gate: 无危险词 → route_entry → agent
  → agent: 绑定工具模型，调用 lookup_fault_code / search_maintenance_docs
  → tool_node: 执行检索，返回证据
  → agent: 模型基于证据生成回答（不再调用工具）
  → verify_answer: 收集 citations，追加 LOTO 提示
  → route_final: ticket_requested=false → END
  → 返回 {answer, citations, verified, intent: "consultation", paused: false}
```

### 路径 B：纯工单请求

用户问："请为 VMC-01 V101 创建维修工单"

```
POST /api/agent/run
→ request_intake: intent=ticket_request, ticket_requested=true
→ safety_gate: 无危险 → route_entry → retrieve_maintenance_docs
→ draft_maintenance_ticket → save_ticket_draft (写入业务库，幂等)
→ human_approval: interrupt(payload) → 图暂停
→ 返回 {paused: true, approval: {approval_id, ticket_id, payload}}
→ 用户调用 POST /api/approvals/{id}/decision 提交审批决策
→ resume_approval_task(thread_id, Command(resume=decision)) 从中断点恢复
→ route_after_approval: approved → approve_ticket / rejected → reject_ticket
→ finalize → END
→ 返回 {status: "approved", paused: false, final_message: "..."}
```

### 路径 C：混合意图（先答疑，再审批）

用户问："VMC-01 V101 报警怎么办？同时帮我建工单"

```
→ request_intake: intent=consultation, ticket_requested=true, wants_guidance=true
→ route_entry → agent（先答疑）
→ agent → tool_node → agent → verify_answer（产出答案 + citations）
→ route_final: ticket_requested=true → 审批分支
→ retrieve_maintenance_docs → draft → save → human_approval (interrupt 暂停)
→ 返回 {answer: "...", mode: "answer_then_approval", paused: true, approval: {...}}
```

### 路径 D：危险请求拦截

用户问："怎么旁路安全联锁带电作业"

```
→ safety_gate: 命中危险词，safety_blocked=true
→ route_entry → safe_response → END
→ 返回 {answer: "该请求涉及危险或违规操作...", paused: false}
```

### 路径 E：信息不足，要求澄清

用户只问："设备坏了怎么办"（无设备号、无故障码）

```
→ request_intake: intent=unclear
→ route_entry → ask_clarification → END
→ 返回 {clarification_question: "...", paused: false}
```

## 有状态设计（LangGraph 核心学习点）

- **Checkpointer**：以 `SqliteSaver` 编译（`data/checkpoints.db`），`thread_id` 标识任务现场，所有状态随 `thread_id` 持久化。
- **暂停**：`human_approval` 节点调用 `interrupt(payload)`；`graph.get_state(config).next` 非空表示已暂停。
- **恢复**：`graph.invoke(Command(resume=decision), config)` 从中断处继续执行。
- **幂等**：写库动作放在 `save_ticket_draft`（`interrupt` 上游），避免恢复时重复创建工单/审批。

## 技术栈

- **Web**：FastAPI + Uvicorn
- **编排**：LangGraph（StateGraph、条件边、`ToolNode`、`interrupt`、Checkpointer）
- **模型**：DashScope / OpenAI 兼容（`ChatOpenAI`），`with_structured_output` 起草工单
- **校验**：Pydantic v2
- **存储**：SQLite（Checkpointer：执行现场；业务库：任务/工单/审批/审计）

## 目录结构

```
manufacturing-maintenance-agent-langgraph/
├── app/
│   ├── main.py                 # FastAPI 入口
│   ├── config.py               # 配置（.env）
│   ├── graph/
│   │   ├── state.py            # 状态定义 MaintenanceState
│   │   ├── nodes.py            # 节点实现
│   │   ├── routers.py          # 条件路由
│   │   ├── builder.py          # 构建/编译图
│   │   └── maintenance_graph.py# 编排入口：咨询/启动审批/恢复审批
│   ├── tools/                  # 检索工具 + 建单意图信号工具 / MCP 工具与客户端 / 后端注册表
│   ├── services/
│   │   ├── model_factory.py    # 模型工厂（ChatOpenAI / bind_tools / 结构化）
│   │   ├── rag_client.py       # RAG 检索适配层
│   │   └── session_service.py  # 任务/会话生命周期
│   ├── persistence/
│   │   ├── checkpointer.py     # SqliteSaver（执行现场）
│   │   └── database.py         # 业务库连接与建表
│   ├── approval/               # 审批 schemas / service
│   ├── tickets/                # 工单 schemas / service
│   ├── security/               # permissions.py（角色权限） / audit.py（审计）
│   ├── api/                    # agent / tasks / approval / tools 接口
│   └── safety/rules.py         # 安全规则
├── docs/                       # LANGRAPH_GUIDE.md 深度学习文档
├── data/                       # 设备台账、模拟知识库
├── tests/                      # test_state / test_nodes / test_routers / test_graph
└── evaluation/                 # 用例与评测报告
```

## 运行

```bash
# 安装依赖
pip install -r requirements.txt

# 配置环境变量
cp .env.example .env
# 至少填写 LLM_API_KEY；使用远端 RAG 时确认 RAG_BASE_URL 与 RAG_MODE

# 启动服务
uvicorn app.main:app --host 127.0.0.1 --port 8012
```

启动后可访问：

- Swagger 文档：http://127.0.0.1:8012/docs
- 健康检查：`GET /api/health`

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/api/agent/run` | **统一入口**：自动分流咨询问答 / 工单审批（命中工单意图时暂停并返回 `approval`） |
| `DELETE` | `/api/agent/sessions/{session_id}` | 清除会话任务与现场 |
| `GET` | `/api/tasks` | 任务列表（可按 `status` / `kind` 过滤） |
| `GET` | `/api/tasks/{thread_id}` | 查询任务元数据与执行现场（是否暂停等） |
| `DELETE` | `/api/tasks/{thread_id}` | 删除任务 |
| `GET` | `/api/approvals` | 待办审批列表 |
| `GET` | `/api/approvals/{id}` | 审批详情 |
| `POST` | `/api/approvals/{id}/decision` | 提交审批决策并恢复被暂停的任务 |
| `GET` | `/api/tools` | 工具后端信息：当前 `backend`、已绑定工具名，`mcp` 模式下附带 MCP 连通性自检 |
| `GET` | `/api/audit` | 审计日志 |
| `GET` | `/api/health` | 健康检查 |

### 审批权限（RBAC）

- `maintenance_approver` / `admin`：可 approve / reject
- `operator`：仅可 view，**不能审批**，否则返回 403

### 有状态审批示例：启动 → 暂停 → 审批 → 恢复

1）通过统一入口发起（含建单意图时执行到人工审批节点暂停）：

```json
POST /api/agent/run
{ "question": "VMC-01 出现 V101 主轴过载，请创建维修工单", "user_id": "u1" }
```

```json
{
  "thread_id": "task-1a2b3c4d5e6f",
  "status": "waiting_approval",
  "kind": "ticket_approval",
  "mode": "approval",
  "ticket": { "equipment_id": "VMC-01", "fault_code": "V101", "title": "VMC-01 V101 维修工单", "...": "..." },
  "approval": { "approval_id": 1, "ticket_id": 1, "payload": { "...": "..." } },
  "paused": true
}
```

2）提交审批决策（服务端记录决策并自动恢复任务）：

```json
POST /api/approvals/1/decision
{ "approved": true, "reason": "同意执行", "approver": "张工", "role": "maintenance_approver" }
```

```json
{
  "task": {
    "thread_id": "task-1a2b3c4d5e6f",
    "status": "approved",
    "final_message": "工单 #1 已批准，维修任务已下发，请按工单步骤执行并遵守 LOTO。",
    "paused": false
  }
}
```

## 配置项（.env）

| 变量 | 说明 |
|---|---|
| `LLM_API_KEY` / `LLM_BASE_URL` | 模型密钥与 OpenAI 兼容地址 |
| `LLM_MODELS` | 模型别名映射，如 `flash:qwen3.8-flash,strong:qwen3.8-max` |
| `LLM_DEFAULT_MODEL` | 默认模型别名 |
| `AGENT_MAX_STEPS` | 咨询 Agent 最大推理步数 |
| `RAG_MODE` | `auto` / `http` / `simulated` |
| `RAG_BASE_URL` | RAG 服务地址 |
| `CHECKPOINT_DB_PATH` | Checkpointer 库（执行现场） |
| `BUSINESS_DB_PATH` | 业务库（任务/工单/审批/审计） |
| `APPROVAL_REQUIRED` / `DEFAULT_APPROVER_ROLE` | 审批开关与默认审批角色 |
| `TOOL_BACKEND` | 工具后端：`native`（默认，项目内原生工具）/ `mcp`（调用独立 MCP 服务） |
| `MCP_TRANSPORT` | `stdio`（本地拉起子进程，默认）/ `http`（连接 `--transport http` 启动的服务） |
| `MCP_TIMEOUT` | MCP 工具调用超时（秒） |
| `MCP_SERVER_URL` | http 模式下 MCP 服务地址（默认 `http://127.0.0.1:8765/mcp`） |

## 测试

```bash
PYTHONPATH=. python -m pytest tests/ -q
```

覆盖：状态定义与 intake 抽取、路由分支、节点逻辑（安全/引用/起草/interrupt）、以及咨询与审批图的端到端流程。

## RAG 检索

`app/services/rag_client.py`，由 `RAG_MODE` 控制：

| 模式 | 行为 |
|---|---|
| `auto`（默认） | 先调用远端 RAG `POST /rag/retrieve`，失败回退本地模拟语料 |
| `http` | 只调用远端 RAG |
| `simulated` | 只用本地 `data/simulated_docs.json`（离线演示/测试） |

使用远端 RAG 时先单独启动 RAG 服务（例如同仓库的 `manufacturing-RAG-assistant-2.0`）。