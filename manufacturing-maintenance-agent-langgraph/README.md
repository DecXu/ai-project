# Manufacturing Maintenance Agent LangGraph

一个面向制造业设备维修场景的智能 Agent 服务，基于 **LangGraph** 把工作流显式化为"节点 + 条件路由"，并升级为**可保存执行现场、暂停等待人工审批、之后恢复执行**的有状态任务系统。

- 对外：**FastAPI** 提供咨询问答、任务管理、审批、审计接口。
- 对内：两个 LangGraph 工作流（咨询问答 / 工单审批），由 `SqliteSaver` Checkpointer 持久化执行现场。
- 所有设备、报警、维修资料信息都通过工具 + RAG 检索获得，工具只返回带来源的证据，不编造；维修类回答强制 LOTO 与验收提示。

## 核心特性

- **统一入口**：`POST /api/agent/run` 同一入口接收问题，`request_intake` 判断意图后自动分流——咨询直接回答、工单请求自动进入审批并暂停，无需调用方区分接口。
- **单图分流**
  - 咨询分支：`request_intake → safety_gate → route_entry → (ask_clarification | safe_response | agent)`，`agent` 与 `ToolNode` 构成工具调用循环，`verify_answer` 汇总证据与安全兜底。
  - 工单审批分支（与咨询分支同一张图）：`retrieve_maintenance_docs → draft_maintenance_ticket → save_ticket_draft → human_approval →(批准/拒绝)→ finalize`。
- **有状态任务系统**：用 Checkpointer + `interrupt()` / `Command(resume=...)` 实现暂停与恢复；任务生命周期 `created → running → waiting_approval → completed / rejected`。
- **工具与建单信号**：三个只读检索工具（`get_equipment_profile`、`lookup_fault_code`、`search_maintenance_docs`）绑定给 agent；另有一个"建单意图信号"工具 `request_maintenance_ticket`——agent 调用它**只表示用户想建单**，图据此路由进审批分支，**不直接建单**。真正的建单由审批分支的 `save_ticket_draft` 节点完成。
- **RAG 检索适配**：`auto` / `http` / `simulated` 三种后端。
- **安全规则**：危险操作拦截、维修类回答自动追加 LOTO 与验收提示。
- **权限与审计**：审批按角色鉴权（`operator` 不能审批），关键动作写审计日志。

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
│   │   ├── state.py            # 两个图的状态定义
│   │   ├── nodes.py            # 节点实现
│   │   ├── routers.py          # 条件路由
│   │   ├── builder.py          # 构建/编译两个图
│   │   └── maintenance_graph.py# 编排入口：咨询/启动审批/恢复审批
│   ├── tools/                  # 检索工具 + 建单意图信号工具
│   ├── services/
│   │   ├── model_factory.py    # 模型工厂（ChatOpenAI / bind_tools / 结构化）
│   │   ├── rag_client.py       # RAG 检索适配层
│   │   └── session_service.py  # 任务/会话生命周期
│   ├── persistence/
│   │   ├── checkpointer.py     # SqliteSaver（执行现场）
│   │   └── database.py         # 业务库连接与建表
│   ├── approval/               # 审批 schemas / repository / service
│   ├── tickets/                # 工单 schemas / repository / service
│   ├── security/
│   │   ├── permissions.py      # 角色权限
│   │   └── audit.py            # 审计日志
│   ├── api/                    # agent / tasks / approval 接口
│   ├── schemas/maintenance.py  # API 请求/响应模型
│   └── safety/rules.py         # 安全规则
├── data/                       # 设备台账、模拟知识库
├── tests/                      # test_state / test_nodes / test_routers / test_graph
├── evaluation/                 # 用例与评测报告
└── docs/                       # 架构/状态/路由/工具/周报
```

## 工作流

整个项目是**一张图**（`build_main_graph`），一个 `POST /api/agent/run` 入口，按意图自动分流：

```text
START → request_intake → safety_gate → route_entry
  ├─ 危险请求 → safe_response      → END
  ├─ 信息不足 → ask_clarification   → END
  ├─ 正常咨询 → agent → (tool_node 循环) → verify_answer ─┬─(无建单意图)→ END
  │                                                       └─(带建单意图/混合)→ 审批分支
  └─ 工单请求 → 审批分支
         retrieve_maintenance_docs → draft_maintenance_ticket → save_ticket_draft
              → human_approval（interrupt 暂停）
                    ├─ 批准 → approve_ticket ─┐
                    └─ 拒绝 → reject_ticket  ─┴→ finalize → END
```

- 咨询响应带 `answer`；工单响应带 `paused=true` 与 `approval.approval_id`，随后调用审批接口恢复。
- **混合意图**（"怎么办？同时帮我建工单"）：先经 `agent` 给出答案，`verify_answer` 之后再转入审批分支暂停，一次返回"答案 + 待审批工单"（`mode=answer_then_approval`）。
- 需要"不看措辞、强制发起工单"时用 `POST /api/tasks`（内部 `force_intent=ticket_request`）。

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
| `POST` | `/api/tasks` | 强制发起工单审批任务（不依赖措辞），执行到人工审批后暂停 |
| `GET` | `/api/tasks` | 任务列表（可按 `status` / `kind` 过滤） |
| `GET` | `/api/tasks/{thread_id}` | 查询任务元数据与执行现场（是否暂停等） |
| `DELETE` | `/api/tasks/{thread_id}` | 删除任务 |
| `GET` | `/api/approvals` | 待办审批列表 |
| `GET` | `/api/approvals/{id}` | 审批详情 |
| `POST` | `/api/approvals/{id}/decision` | 提交审批决策并恢复被暂停的任务 |
| `GET` | `/api/audit` | 审计日志 |
| `GET` | `/api/health` | 健康检查 |

### 咨询问答

```json
POST /api/agent/run
{ "session_id": "operator-a", "question": "VMC-01 出现 V101 报警怎么处理" }
```

```json
{
  "session_id": "operator-a",
  "answer": "V101 为主轴驱动过载报警（FC-001 第1页）……维修前须执行 LOTO……",
  "intent": "consultation",
  "citations": [{ "doc_id": "FC-001", "page": 1, "content": "...", "score": 0.9, "is_simulated": true }],
  "steps_used": 2,
  "verified": true,
  "model": "qwen3.8-flash"
}
```

### 有状态审批：启动 → 暂停 → 审批 → 恢复

> 既可用 `POST /api/agent/run` 直接问一句带工单意图的话（如"…请创建维修工单"）自动进入审批并暂停，也可用 `POST /api/tasks` 强制发起。下面以 `/api/tasks` 演示。

1）启动审批任务（执行到人工审批节点暂停）：

```json
POST /api/tasks
{ "question": "VMC-01 出现 V101 主轴过载，请创建维修工单", "user_id": "u1" }
```

```json
{
  "thread_id": "task-1a2b3c4d5e6f",
  "status": "waiting_approval",
  "kind": "ticket_approval",
  "ticket": { "equipment_id": "VMC-01", "fault_code": "V101", "title": "VMC-01 V101 维修工单", "...": "..." },
  "approval": { "approval_id": 1, "ticket_id": 1, "payload": { "...": "..." } },
  "paused": true
}
```

2）查看待办审批：

```http
GET /api/approvals?status=pending
```

3）提交审批决策（服务端记录决策并自动恢复任务）：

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

> `role` 需具备审批权限（`maintenance_approver` 或 `admin`），否则返回 403。

## 有状态设计要点

- **Checkpointer**：两图均以 `SqliteSaver` 编译（`data/checkpoints.db`），`thread_id` 标识任务现场。
- **暂停**：`human_approval` 节点调用 `interrupt(payload)`；`graph.get_state(config).next` 非空表示已暂停。
- **恢复**：`graph.invoke(Command(resume=decision), config)` 从中断处继续。
- **幂等**：写库动作放在 `save_ticket_draft`（interrupt 上游），避免恢复时重复创建工单/审批。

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
