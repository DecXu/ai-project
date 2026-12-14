# 路由设计

路由函数集中在 `app/graph/routers.py`。它们**只读状态、返回目标节点名、无副作用**，因此可以脱离图单独做单元测试（见 `tests/test_routers.py`）。

> v2 起整张图只有**三个**路由函数：`route_after_safety` / `route_after_agent` / `route_after_approval`。
> 旧的 `route_entry` / `route_final` 已移除——不再"进门按意图预分流、答完再转审批"。

## route_after_safety（safety_gate 之后）

安全硬闸之后，只看安全标记，**不看意图**：

| 条件 | 返回 |
|---|---|
| `safety_blocked == True`（命中危险词，确定性拦截） | `safe_response` |
| 其他 | `agent` |

危险请求根本不会进入模型循环。这是安全红线，保持确定性。

## route_after_agent（agent 之后）—— 唯一业务分流点

由 LLM 的输出形态决定走咨询还是审批：

| 条件 | 返回 |
|---|---|
| 最后一条消息调用了**建单信号**工具 `request_maintenance_ticket` | `apply_ticket_signal`（并入信号参数后转审批分支，**不执行**该工具） |
| `steps_used >= max_steps` | `verify_answer`（强制收尾，防失控） |
| 最后一条消息含其它 `tool_calls` | `tool_node` |
| 否则（纯文本） | `verify_answer` |

- **意图即输出**：模型调用建单信号工具就代表"用户想建单"；只输出文本就是咨询。路由器拦截该工具调用、不执行、不落库——审批闸门无法被绕过。
- **建单信号优先于 `max_steps`**：即使步数已到上限，只要本轮调用了建单信号，仍会正确进入审批，而不是被误收尾。
- 同时承担**循环上限保护**：模型一直请求检索工具时，达到 `max_steps` 后强制进入验证节点。

## route_after_approval（human_approval 之后）

| 条件 | 返回 |
|---|---|
| `approval_decision.approved == True` | `approve_ticket` |
| 否则 | `reject_ticket` |

两个分支最终都汇入 `finalize`，保证无论批准与否都有统一收尾输出。

## 在 builder 中注册

```python
builder.add_conditional_edges(
    "safety_gate",
    routers.route_after_safety,
    {
        ROUTE_SAFE_RESPONSE: "safe_response",
        ROUTE_AGENT: "agent",
    },
)

builder.add_conditional_edges(
    "agent",
    routers.route_after_agent,
    {
        ROUTE_TOOL_NODE: "tool_node",
        ROUTE_VERIFY: "verify_answer",
        ROUTE_APPROVAL_SIGNAL: "apply_ticket_signal",
    },
)
```

路由函数返回的字符串经第三个参数的映射找到真实节点名，这样路由常量与节点名解耦，便于重命名。条件边的映射必须覆盖路由函数的**全部**可能返回值，否则运行时报错。

## 一个 Agent 内的"混合意图"如何体现

不再需要专门的 `route_final` 来判断"答完是否还要建单"。混合意图直接由模型在**同一条消息**里表达：既输出建议文本，又调用建单信号工具。`route_after_agent` 命中建单信号即转审批；`apply_ticket_signal` 会把同一条消息里的建议文本记入 `answer`，从而回包 `mode=answer_then_approval`。
