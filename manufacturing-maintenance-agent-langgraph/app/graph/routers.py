"""条件路由函数：决定图在分支处走向哪个节点。

路由函数只读状态、返回节点名，不产生副作用，因此可单独单元测试。
"""

from langgraph.graph import END

from . import state as st


def route_entry(state: st.MaintenanceState) -> str:
    """统一入口路由：咨询 / 审批 / 混合(先答疑再审批) / 安全 / 澄清。"""
    if state.get("safety_blocked"):
        return st.ROUTE_SAFE_RESPONSE
    intent = state.get("intent")
    if intent == st.INTENT_DANGEROUS:
        return st.ROUTE_SAFE_RESPONSE
    if intent == st.INTENT_UNCLEAR:
        return st.ROUTE_ASK_CLARIFICATION
    # 强制审批（/api/tasks）：不做答疑，直接进审批
    if state.get("force_intent") == st.INTENT_TICKET:
        return st.ROUTE_APPROVAL_ENTRY
    if state.get("ticket_requested"):
        # 混合意图：既有咨询("该怎么办")又要建单 -> 先到 agent 答疑，再由 verify_answer 转入审批
        if state.get("wants_guidance"):
            return st.ROUTE_AGENT
        # 纯工单请求 -> 直接审批
        return st.ROUTE_APPROVAL_ENTRY
    return st.ROUTE_AGENT


def route_final(state: st.MaintenanceState) -> str:
    """verify_answer 之后：混合意图先出了答案，再转入审批；否则正常结束。"""
    if state.get("ticket_requested"):
        return st.ROUTE_APPROVAL_ENTRY
    return END


def route_after_agent(state: st.MaintenanceState) -> str:
    """agent 之后：建单信号 -> 审批分支；有工具调用 -> 执行工具；否则 -> 验证答案。

    若模型调用了建单意图信号工具 ``request_maintenance_ticket``，**不执行该工具**，
    而是把控制权转入审批分支（检索→起草→保存→人工审批）。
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
