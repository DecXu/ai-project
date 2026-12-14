"""条件路由函数：决定图在分支处走向哪个节点。

路由函数只读状态、返回节点名，不产生副作用，因此可单独单元测试。

v2 结构：
- ``route_after_safety``：安全硬闸之后，危险直接拒绝，其余交给 Agent。
- ``route_after_agent``：Agent 之后——还有只读工具就继续循环；否则进入
  ``verify_answer`` 做引用收集与安全兜底。
- ``route_after_verify``：``verify_answer`` 之后——本轮出现过建单信号则转审批
  （混合意图：先答疑再审批），否则结束。
- ``route_after_approval``：审批之后按决策分流到批准/拒绝。
"""

from langgraph.graph import END

from . import state as st


def route_after_safety(state: st.MaintenanceState) -> str:
    """安全硬闸之后：危险/被拦截 -> 拒绝回答；否则进入 Agent 决策。"""
    if state.get("safety_blocked"):
        return st.ROUTE_SAFE_RESPONSE
    return st.ROUTE_AGENT


def route_after_agent(state: st.MaintenanceState) -> str:
    """Agent 之后：先保证证据收集，再统一收尾到 verify_answer。

    - 本轮还有只读工具调用（且未到步数上限）-> `tool_node` 继续收集证据；
    - 否则（无工具调用 / 到达上限）-> `verify_answer` 做引用收集与安全兜底，
      并让 `route_after_verify` 决定是否转审批。
    """
    messages = state.get("messages") or []
    last = messages[-1] if messages else None
    tool_calls = getattr(last, "tool_calls", None) or [] if last is not None else []

    read_calls = [
        c for c in tool_calls if c.get("name") != st.TICKET_SIGNAL_TOOL_NAME
    ]
    max_steps = state.get("max_steps") or 6
    reached_limit = (state.get("steps_used") or 0) >= max_steps

    if read_calls and not reached_limit:
        return st.ROUTE_TOOL_NODE
    return st.ROUTE_VERIFY


def route_after_verify(state: st.MaintenanceState) -> str:
    """verify_answer 之后：`intent` 为工单（本轮出现过建单信号）-> 转审批；否则结束。

    这里直接读 `verify_answer` 兜底写好的 `intent`，以它为单一真相源；
    不再重复扫描 messages 里的信号 tool_call。
    """
    if state.get("intent") == st.INTENT_TICKET:
        return st.ROUTE_APPROVAL_SIGNAL
    return END


def route_after_approval(state: st.MaintenanceState) -> str:
    """人工审批之后：批准 -> approve_ticket；拒绝 -> reject_ticket。"""
    decision = state.get("approval_decision") or {}
    if bool(decision.get("approved")):
        return st.ROUTE_APPROVE
    return st.ROUTE_REJECT
