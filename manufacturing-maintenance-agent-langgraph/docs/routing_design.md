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

## route_after_agent（agent 之后）—— 先收集证据，再统一收尾

这一层只负责"要不要继续收集证据 / 何时收尾"，**不再直接决定审批**：

| 条件 | 返回 |
|---|---|
| 本轮还有**只读工具**调用，且未到 `max_steps` | `tool_node`（继续收集证据） |
| 否则（无工具调用，或已到 `max_steps`） | `verify_answer`（做引用收集 + 安全兜底） |

## route_after_verify（verify_answer 之后）—— 收尾后决定是否转审批

所有非工具路径都先经过 `verify_answer`，因此"咨询建议（含引用、LOTO 兜底、verified）"
一定先产出，再决定是否进入审批：

| 条件 | 返回 |
|---|---|
| `intent == ticket_request`（即本轮出现过建单信号，由 `verify_answer` 兜底写入） | `apply_ticket_signal`（混合意图：先答疑再审批） |
| 否则 | `END`（纯咨询结束） |

- **以 `intent` 为单一真相源**：`verify_answer` 根据"本轮是否出现过建单信号"兜底写 `intent`，路由直接读它，不再重复扫描 messages 里的信号 tool_call。

- **意图即输出**：模型调用建单信号工具就代表"用户想建单"。真正落库仍在审批分支的 `save_ticket_draft`，审批闸门无法被绕过。
- **审批前必先给出建议**：因为审批只能从 `verify_answer` 之后转过去，所以只要是"信号 + 有建议文本"的混合意图，返回给调用方的 `answer`（及其 `citations` / `verified` / LOTO 兜底）在挂起审批前就已经就绪。
- **信号不打断证据收集**：同一轮里"信号 + 检索"会先执行检索、回到 Agent 依据证据答疑，`verify_answer` 收尾后才转审批。
- **信号优先于 `max_steps`**：步数触顶时也会先走 `verify_answer`，本轮出现过信号则仍会进入审批，而不是被误收尾。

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
    },
)

builder.add_conditional_edges(
    "verify_answer",
    routers.route_after_verify,
    {
        ROUTE_APPROVAL_SIGNAL: "apply_ticket_signal",
        END: END,
    },
)
```

路由函数返回的字符串经第三个参数的映射找到真实节点名，这样路由常量与节点名解耦，便于重命名。条件边的映射必须覆盖路由函数的**全部**可能返回值，否则运行时报错。

## 一个 Agent 内的"混合意图"如何体现

混合意图由模型在**同一条消息**里表达：既输出建议文本，又调用建单信号工具（或先调检索、再在末条消息给出建议+信号）。流程是：`route_after_agent` 先把该轮证据收集完，进入 `verify_answer` 完成引用收集、安全兜底与 `verified` 置位；随后 `route_after_verify` 检测到本轮出现过信号，转到 `apply_ticket_signal` 进入审批。这样回包同时带有 `answer`（建议）与 `approval`（待审批工单），`mode=answer_then_approval`——**咨询建议在挂起审批之前就已完整产出**。
