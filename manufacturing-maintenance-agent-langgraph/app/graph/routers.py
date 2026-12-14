"""条件路由函数：决定图在分支处走向哪个节点。

路由函数只读状态、返回节点名，不产生副作用，因此可单独单元测试。

与旧版相比：
- 移除 ``route_entry`` / ``route_final``：不再"进门按意图预分流、答完再转审批"。
- 新增 ``route_after_safety``：安全硬闸之后，危险直接拒绝，其余统一交给 Agent。
- ``route_after_agent`` 成为唯一业务分流点：由 LLM 是否调用建单信号工具决定
  走咨询结束还是进入审批分支。
"""

from . import state as st


def route_after_safety(state: st.MaintenanceState) -> str:
    """安全硬闸之后：危险/被拦截 -> 拒绝回答；否则进入 Agent 决策。"""
    if state.get("safety_blocked"):
        return st.ROUTE_SAFE_RESPONSE
    return st.ROUTE_AGENT


def route_after_agent(state: st.MaintenanceState) -> str:
    """Agent 之后（唯一业务分流点）：

    - 调用建单意图信号工具 ``request_maintenance_ticket`` -> 进入审批分支
      （先 apply_ticket_signal 合并参数，再检索→起草→保存→人工审批）；
    - 另有工具调用 -> 执行只读检索工具，循环回 Agent；
    - 达到最大步数 -> 直接验证答案；
    - 否则（纯咨询，无工具调用）-> 验证答案，随后结束。
    """
    messages = state.get("messages") or []
    last = messages[-1] if messages else None
    tool_calls = getattr(last, "tool_calls", None) or [] if last is not None else []

    if any(call.get("name") == st.TICKET_SIGNAL_TOOL_NAME for call in tool_calls):
        return st.ROUTE_APPROVAL_SIGNAL

    max_steps = state.get("max_steps") or 6
    if (state.get("steps_used") or 0) >= max_steps:
        return st.ROUTE_VERIFY
    if tool_calls:
        return st.ROUTE_TOOL_NODE
    return st.ROUTE_VERIFY


def route_after_approval(state: st.MaintenanceState) -> str:
    """人工审批之后：批准 -> approve_ticket；拒绝 -> reject_ticket。"""
    decision = state.get("approval_decision") or {}
    if bool(decision.get("approved")):
        return st.ROUTE_APPROVE
    return st.ROUTE_REJECT
