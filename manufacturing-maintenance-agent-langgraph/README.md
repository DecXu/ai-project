# Manufacturing Maintenance Agent LangGraph

一个面向制造业设备维修场景的智能 Agent 服务，基于 **LangGraph** 把工作流显式化为"节点 + 条件路由"，并升级为**可保存执行现场、暂停等待人工审批、之后恢复执行**的有状态任务系统。

- 对外：**FastAPI** 提供咨询问答、任务管理、审批、审计接口。
- 对内：单张 LangGraph 图内由**单 Agent 节点端到端决策**（咨询直接答 / 建单转审批），由 `SqliteSaver` Checkpointer 保存每一次执行的现场。
- 所有设备、报警、维修资料信息都通过工具 + RAG 检索获得，工具只返回带来源的证据，不编造；维修类回答强制 LOTO 与验收提示。

> 📖 **深度学习文档**：图结构、条件路由、执行路径、有状态机制（Checkpointer / interrupt / Command.resume）与本次架构重构见 [`docs/`](docs/) 目录，重点推荐 [`docs/graph_architecture.md`](docs/graph_architecture.md) 与 [`docs/single_agent_intent_refactor.md`](docs/single_agent_intent_refactor.md)。

---

## 在总体项目（AI-Project）中的位置

本仓库 `ai-project` 是一个 AI 应用开发学习项目集合，本目录是「制造业设备维修」系列的 **LangGraph 进阶版**。当前总体结构与各子项目关系如下：

```text
ai-project/
├── manufacturing-RAG-assistant-1.0/            # 基础 RAG：解析 → 切块 → 向量检索 → 生成
├── manufacturing-RAG-assistant-2.0/            # 进阶 RAG：Query Rewrite + 向量/BM25 混合 + RRF + Rerank（含 frontend/）
├── manufacturing-maintenance-agent/            # 维修 Agent 第 1 版：手写 tool-calling Agent Loop
├── manufacturing-maintenance-agent-langchain/  # 维修 Agent 第 2 版：LangChain create_agent / LCEL
├── manufacturing-maintenance-agent-langgraph/  # 维修 Agent 第 3 版（本项目）：LangGraph 图 + 有状态审批
├── manufacturing-maintenance-mcp/              # 独立 MCP 服务：把四个工具暴露为标准 MCP 工具（可作本项目工具后端）
├── manufacturing-maintenance-frontend/         # 前端（React + Vite）：对接本项目后端，代理 /api → 127.0.0.1:8012
├── ai-sales-assistant/                         # 销售线索分析 API（1.0）
├── ai-sales-assistant-2.0/                     # 企业 AI 销售助手（多工具 / 流式 / 成本统计）
└── poly-llm-chat/                              # 命令行多模型聊天程序
```

与本项目直接协作的组件：

- **后端（本项目）**：默认端口 `8012`，提供 Agent / 任务 / 审批 / 工具 / 审计接口。
- **前端**：`manufacturing-maintenance-frontend`，提供对话、任务列表、审批三个页面，Vite 开发服务器把 `/api` 代理到 `http://127.0.0.1:8012`（也可用 `VITE_API_BASE` 直连）。
- **工具后端（可选）**：默认用本项目原生工具；`TOOL_BACKEND=mcp` 时切换到 `manufacturing-maintenance-mcp`（工具名/参数/返回结构一致，可无缝切换）。
- **RAG 后端（可选）**：`RAG_MODE=http` 时依赖 `manufacturing-RAG-assistant-2.0` 的 `/rag/retrieve` 接口。

> 演进脉络：`manufacturing-maintenance-agent`（手写循环）→ `manufacturing-maintenance-agent-langchain`（LangChain 抽象）→ **本项目**（LangGraph 显式图 + Checkpointer 有状态审批）。

---

## 核心设计（两条原则）

1. **意图由 LLM 在运行期决定，进门不预判**：单一 Agent 节点根据 System Prompt 一次性决定"咨询直接给建议"或"调用建单信号工具 → 转人工审批"，不再有进门前的确定性意图分类。
2. **对话连续性与现场地址分离**：每次请求独立一条 `thread_id`（现场地址，只管"这一次执行"的保存/暂停/恢复，**绝不跨请求复用**）；多轮对话记忆由按 `session_id` 维护的 transcript 显式搬运（`SessionMemoryService`），不靠复用 thread。

## 核心特性

- **统一入口**：`POST /api/agent/run` 同一入口接收问题，由 Agent 节点在运行期判定并执行——咨询直接回答、建单自动进入审批并暂停，无需调用方区分接口。
- **单图 + 单 Agent 决策**
  - 设备号/故障码在入口 `run_entry` 抽取后注入 `inputs` → `safety_gate`（确定性安全硬闸）→ `agent`。
  - `agent` 与 `ToolNode` 构成工具调用循环；最后一个消息若调用建单信号工具则转审批，否则 `verify_answer` 汇总证据与安全兜底后结束。
  - 工单审批分支（同一张图）：`apply_ticket_signal → retrieve_maintenance_docs → draft_maintenance_ticket → save_ticket_draft → human_approval →(批准/拒绝)→ finalize`。
  - 混合意图：Agent 可在同一条消息里既给建议文本、又调用建单工具，一次返回"答案 + 待审批工单"（`mode=answer_then_approval`）。
- **有状态任务系统**：Checkpointer + `interrupt()` / `Command(resume=...)` 实现暂停与恢复；任务生命周期 `created → running → waiting_approval → completed / rejected`。
- **工具与建单信号**：三个只读检索工具（`get_equipment_profile`、`lookup_fault_code`、`search_maintenance_docs`）绑定给 agent；另有"建单意图信号"工具 `request_maintenance_ticket`——agent 调用它**只表示用户想建单**，图据此路由进审批分支，**不直接建单**。真正的建单由审批分支的 `save_ticket_draft` 节点完成。
- **工具后端可切换（原生 / MCP）**：通过 `TOOL_BACKEND` 在「项目内原生工具」与「独立 MCP 服务」间切换，工具名称/参数/返回结构一致。
- **RAG 检索适配**：`auto` / `http` / `simulated` 三种后端。
- **安全规则**：危险操作拦截、维修类回答自动追加 LOTO 与验收提示。
- **权限与审计**：审批按角色鉴权（`operator` 不能审批），关键动作写审计日志。

## 图的结构（完整拓扑）

项目只构建**一张图** `build_main_graph()`，先收集证据、统一收尾，再决定是否转审批：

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

### 节点列表

| 节点 | 所属分支 | 职责 |
|---|---|---|
| `safety_gate` | 公共前置 | 确定性危险词筛查，命中即拦截并写 `intent=dangerous` |
| `safe_response` | 咨询 | 危险请求直接拒绝，返回安全提示 |
| `agent` | 公共/咨询 | 绑定工具的模型节点；**唯一决策点**（咨询给建议 / 建单调信号工具） |
| `tool_node` | 咨询 | LangGraph 内置 `ToolNode`，执行只读检索工具 |
| `verify_answer` | 咨询/收尾 | 取本轮末段有文本的 AI 消息为答案（含"建议+信号"同消息），收集**本轮**工具引用（citations），应用安全策略（LOTO 兜底），`verified` 标记，兜底写意图 |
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

## 执行路径（完整场景拆解）

### 路径 A：纯咨询问答

用户问："VMC-01 出现 V101 报警怎么处理"

```
POST /api/agent/run
  → run_entry: 入口抽取 VMC-01 / V101 注入 inputs
  → safety_gate: 无危险词 → agent
  → agent: 调用 lookup_fault_code / search_maintenance_docs
  → tool_node: 执行检索，返回证据
  → agent: 基于证据生成回答（不再调用工具）
  → route_after_agent: 无工具调用 → verify_answer（收集引用 + LOTO 兜底）
  → route_after_verify: 无信号 → END
  → 返回 {answer, citations, verified, intent: "consultation", paused: false}
```

### 路径 B：建单请求（Agent 调用建单信号工具）

用户问："请为 VMC-01 V101 创建维修工单"

```
POST /api/agent/run
  → safety_gate: 无危险 → agent
  → agent: 调用 request_maintenance_ticket（信号）
  → route_after_agent: 收尾 → verify_answer（无建议文本，answer 为空）
  → route_after_verify: 本轮出现过信号 → apply_ticket_signal
  → retrieve_maintenance_docs → draft_maintenance_ticket → save_ticket_draft
  → human_approval: interrupt(payload) → 图暂停
  → 返回 {paused: true, mode: "approval", approval: {approval_id, ticket_id, payload}}
  → POST /api/approvals/{id}/decision → resume_approval_task(thread_id, Command(resume=...))
  → route_after_approval → approve_ticket / reject_ticket → finalize → END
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
```

### 路径 D：危险请求拦截

用户问："怎么旁路安全联锁带电作业"

```
→ safety_gate: 命中危险词 → safety_blocked=true → route_after_safety → safe_response → END
→ 返回 {answer: "该请求涉及危险或违规操作...", paused: false}
```

### 路径 E：信息不足 / 需要澄清

信息不足不再有确定性分流；由 Agent 根据对话直接回复（例如提示用户补充设备号、故障码与现象），`mode=consultation`。

## 有状态设计（LangGraph 核心学习点）

- **Checkpointer**：以 `SqliteSaver` 编译（`data/checkpoints.db`），`thread_id` 标识**单次执行现场**，每条请求独立一条。
- **暂停**：`human_approval` 节点调用 `interrupt(payload)`；`graph.get_state(config).next` 非空表示已暂停。
- **恢复**：`graph.invoke(Command(resume=decision), config)` 从中断处继续执行；`thread_id` 即恢复句柄。
- **幂等**：写库动作放在 `save_ticket_draft`（`interrupt` 上游），避免恢复时重复创建工单/审批。
- **连续性**：`SessionMemoryService` 按 `session_id` 维护问答 transcript，进门拼进输入、结束回写；与 thread 解耦。

## 技术栈

- **Web**：FastAPI + Uvicorn
- **编排**：LangGraph（StateGraph、条件边、`ToolNode`、`interrupt`、Checkpointer）
- **模型**：DashScope / OpenAI 兼容（`ChatOpenAI`），`with_structured_output` 起草工单
- **校验**：Pydantic v2
- **存储**：SQLite（Checkpointer：执行现场；业务库：任务/工单/审批/审计/会话记忆）

## 目录结构

```
manufacturing-maintenance-agent-langgraph/
├── app/
│   ├── main.py                 # FastAPI 入口
│   ├── config.py               # 配置（.env）
│   ├── graph/
│   │   ├── state.py            # 状态定义 MaintenanceState
│   │   ├── nodes.py            # 节点实现
│   │   ├── routers.py          # 条件路由（4 个）
│   │   ├── builder.py          # 构建/编译图
│   │   └── maintenance_graph.py# 编排入口：run_entry / resume_approval_task / get_task_state
│   ├── tools/                  # 检索工具 + 建单意图信号工具 / MCP 工具与客户端 / 后端注册表
│   ├── services/
│   │   ├── model_factory.py    # 模型工厂（ChatOpenAI / bind_tools / 结构化）
│   │   ├── rag_client.py       # RAG 检索适配层
│   │   ├── session_service.py  # 任务生命周期（tasks 表）
│   │   └── memory_service.py   # 会话记忆 transcript（session_memory 表）
│   ├── schemas/                # 接口请求/响应模型（maintenance / tools）
│   ├── persistence/
│   │   ├── checkpointer.py     # SqliteSaver（执行现场）
│   │   └── database.py         # 业务库连接与建表
│   ├── approval/               # 审批 schemas / repository / service
│   ├── tickets/                # 工单 schemas / repository / service
│   ├── security/               # permissions.py（角色权限） / audit.py（审计）
│   ├── api/                    # agent / tasks / approval / tools 接口
│   └── safety/rules.py         # 安全规则（确定性）
├── docs/                       # 架构、路由、状态、HITL 副作用、重构等设计文档
├── data/                       # 设备台账、模拟知识库、SQLite 库（业务库 + Checkpointer）
├── tests/                      # test_state / test_nodes / test_routers / test_graph
├── evaluation/                 # 用例与评测报告
├── .env.example                # 环境变量示例
└── requirements.txt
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
| `POST` | `/api/agent/run` | **统一入口**：Agent 端到端决策，命中建单时暂停并返回 `approval` |
| `DELETE` | `/api/agent/sessions/{session_id}` | 清除会话任务、会话记忆与现场 |
| `GET` | `/api/tasks` | 任务列表（可按 `status` / `kind` 过滤） |
| `GET` | `/api/tasks/{thread_id}` | 查询任务元数据与执行现场（是否暂停等） |
| `DELETE` | `/api/tasks/{thread_id}` | 删除任务 |
| `GET` | `/api/approvals` | 待办审批列表 |
| `GET` | `/api/approvals/{id}` | 审批详情 |
| `POST` | `/api/approvals/{id}/decision` | 提交审批决策并恢复被暂停的任务 |
| `GET` | `/api/tools` | 工具后端信息：当前 `backend`、已绑定工具名，`mcp` 模式下附带连通性自检 |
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
| `BUSINESS_DB_PATH` | 业务库（任务/工单/审批/审计/会话记忆） |
| `APPROVAL_REQUIRED` / `DEFAULT_APPROVER_ROLE` | 审批开关与默认审批角色 |
| `TOOL_BACKEND` | 工具后端：`native`（默认，项目内原生工具）/ `mcp`（调用独立 MCP 服务） |
| `MCP_TRANSPORT` | `stdio`（本地拉起子进程，默认）/ `http`（连接 `--transport http` 启动的服务） |
| `MCP_TIMEOUT` | MCP 工具调用超时（秒） |
| `MCP_SERVER_URL` | http 模式下 MCP 服务地址（默认 `http://127.0.0.1:8765/mcp`） |

## 测试

```bash
PYTHONPATH=. python -m pytest tests/ -q
```

覆盖：状态/抽取、路由分支、节点逻辑（安全/引用/起草/interrupt）、咨询与审批图的端到端流程、混合意图、以及"thread 不复用但历史连续"的职责分离。

## RAG 检索

`app/services/rag_client.py`，由 `RAG_MODE` 控制：

| 模式 | 行为 |
|---|---|
| `auto`（默认） | 先调用远端 RAG `POST /rag/retrieve`，失败回退本地模拟语料 |
| `http` | 只调用远端 RAG |
| `simulated` | 只用本地 `data/simulated_docs.json`（离线演示/测试） |

使用远端 RAG 时先单独启动 RAG 服务（例如同仓库的 `manufacturing-RAG-assistant-2.0`）。
