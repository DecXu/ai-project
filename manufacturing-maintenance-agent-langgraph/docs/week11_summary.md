# Week 11 小结：从 Agent 到"有状态任务系统"

> ⚠️ 本文为 v1 架构的历史小结。后续做了 v2 重构（单 Agent 端到端决策 + 对话连续性/现场地址分离），文中 `route_entry` / `route_final` / `ask_clarification` / 确定性意图分类等已被移除。最新架构见 [`graph_architecture.md`](graph_architecture.md) 与 [`single_agent_intent_refactor.md`](single_agent_intent_refactor.md)。

## 本周目标

在上一版基于 LangChain `create_agent` 的维修助手基础上：

1. 用 **LangGraph** 把流程显式化为"节点 + 边 + 条件路由"，让控制流可读、可测、可文档化；
2. 升级为**可保存执行现场、暂停等待人工审批、之后恢复执行**的有状态任务系统；
3. 补齐持久化、审批、工单、权限、审计等工程化分层。

## 做了什么

### 1. 两个显式工作流（统一为一张图）

- **统一入口（单图）**：`request_intake → safety_gate → route_entry` 依据意图分流；咨询走 agent 工具循环，工单走审批并暂停。`POST /api/agent/run` 一个入口即可。
- **咨询问答分支**：`request_intake → safety_gate → route_entry → (ask_clarification | safe_response | agent)`，其中 agent 与 ToolNode 构成工具调用循环，最后由 `verify_answer` 汇总证据与安全兜底。
- **工单审批分支**：与咨询分支同一张图：`retrieve_maintenance_docs → draft_maintenance_ticket → save_ticket_draft → human_approval →(批准/拒绝)→ finalize`。
- 整张系统只有 **一张图** `build_main_graph`，所有入口（运行/恢复/查询）都复用它。

### 2. 有状态任务系统

- 用 `SqliteSaver` 作为 Checkpointer，以 `thread_id` 标识任务，天然支持"保存现场 + 恢复"。
- 审批节点用 `interrupt()` 暂停；外部提交决策后用 `Command(resume=...)` 恢复。
- 业务侧用 `SessionService` 记录任务生命周期（`created → running → waiting_approval → completed / rejected`）。

### 3. 工程分层

- `persistence`：Checkpointer 与业务库分离（`checkpoints.db` / `business.db`）。
- `tickets` / `approval`：领域模型、仓储、服务分层，工单状态与审批状态联动。
- `security`：基于角色的审批权限（`operator` 不能审批，`maintenance_approver` / `admin` 可以）+ 审计日志。
- `api`：`/api/agent/run`、`/api/tasks`、`/api/approvals`、`/api/audit`。

## 关键经验

1. **interrupt 节点会被重放**：所有副作用必须放在 interrupt 的上游节点，保证恢复时不重复写库。
2. **状态必须可序列化**：状态里放 `dict` 与 LangChain 消息，Pydantic 对象在节点内校验后 `model_dump()`。
3. **路由函数保持纯函数**：只读状态、返回节点名，便于单元测试与重构。
4. **兜底很重要**：结构化起草在无模型时退回启发式，审批流在离线环境也能完整跑通与测试。

## 测试与验证

- 30 个单元/集成测试全部通过（状态、路由、节点、图）。
- 通过 `TestClient` 走通：创建任务→暂停→查询待办→提交审批→恢复→工单状态联动→审计记录。
- 权限校验：`operator` 角色审批返回 403。

## 下一步

- 接入真实 RAG 服务与更强模型，评估草稿质量。
- 增加审批超时、驳回后重起草（回到 `draft_maintenance_ticket` 的环路）。
- 引入前端审批台与消息推送。
