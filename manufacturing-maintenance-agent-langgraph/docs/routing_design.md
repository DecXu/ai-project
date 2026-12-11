# 路由设计

路由函数集中在 `app/graph/routers.py`。它们**只读状态、返回目标节点名、无副作用**，因此可以脱离图单独做单元测试（见 `tests/test_routers.py`）。整张图用到四个路由函数：`route_entry` / `route_after_agent` / `route_final` / `route_after_approval`。

## route_entry（safety_gate 之后）

决定"咨询 / 审批 / 混合(先答疑再审批) / 安全 / 澄清"：

| 条件 | 返回 |
|---|---|
| `safety_blocked == True` | `safe_response` |
| `intent == dangerous` | `safe_response` |
| `intent == unclear` | `ask_clarification` |
| `force_intent == ticket_request`（/api/tasks 强制） | `retrieve_maintenance_docs` |
| `ticket_requested == True` 且 `wants_guidance == True`（混合） | `agent`（先答疑） |
| `ticket_requested == True`（纯工单） | `retrieve_maintenance_docs`（直接审批） |
| 其他 | `agent` |

安全优先：命中危险词或危险意图直接进入安全边界回复，不进入模型循环。

## route_after_agent（agent 之后）

决定"转审批 / 继续用工具 / 收尾"：

| 条件 | 返回 |
|---|---|
| 最后一条消息调用了**建单信号**工具 `request_maintenance_ticket` | `apply_ticket_signal`（并入信号参数后转审批分支，**不执行**该工具） |
| `steps_used >= max_steps` | `verify_answer`（强制收尾，防失控） |
| 最后一条消息含其它 `tool_calls` | `tool_node` |
| 否则 | `verify_answer` |

- **建单信号优先**：LLM 通过调用 `request_maintenance_ticket` 表达"用户想建单"，路由器拦截该调用并转入审批分支，既不执行工具，也不让它落库——审批闸门因此无法被绕过。
- 同时承担**循环上限保护**：即便模型一直请求检索工具，也会在达到 `max_steps` 后强制进入验证节点。

## route_final（verify_answer 之后）

无论咨询回答是怎么产生的，收尾前再判一次"是否还要建单"：

| 条件 | 返回 |
|---|---|
| `ticket_requested == True`（咨询+工单混合） | `retrieve_maintenance_docs`（带着已生成的 `answer` 去审批暂停） |
| 否则 | `END` |

这就是"一次请求同时返回答案 + 待审批工单"的落点。

## route_after_approval（human_approval 之后）

根据审批决策分支：

| 条件 | 返回 |
|---|---|
| `approval_decision.approved == True` | `approve_ticket` |
| 否则 | `reject_ticket` |

两个分支最终都汇入 `finalize`，保证无论批准与否都有统一的收尾输出。

## 在 builder 中注册

```python
builder.add_conditional_edges(
    "safety_gate",
    routers.route_entry,
    {
        ROUTE_ASK_CLARIFICATION: "ask_clarification",
        ROUTE_SAFE_RESPONSE: "safe_response",
        ROUTE_AGENT: "agent",
        ROUTE_APPROVAL_ENTRY: "retrieve_maintenance_docs",
    },
)
```

路由函数返回的字符串经第三个参数的映射找到真实节点名，这样路由常量与节点名解耦，便于重命名。条件边的映射必须覆盖路由函数的**全部**可能返回值（包括 `END`），否则运行时报错。
