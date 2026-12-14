"""路由函数单元测试。"""

from langchain_core.messages import AIMessage, HumanMessage

from app.graph import routers
from app.graph import state as st


def test_route_after_safety_blocked_goes_safe():
    out = routers.route_after_safety({"safety_blocked": True})
    assert out == st.ROUTE_SAFE_RESPONSE


def test_route_after_safety_clean_goes_agent():
    assert routers.route_after_safety({"safety_blocked": False}) == st.ROUTE_AGENT


def test_route_after_agent_with_tool_calls():
    msg = AIMessage(content="", tool_calls=[{"name": "x", "args": {}, "id": "1"}])
    out = routers.route_after_agent({"messages": [HumanMessage(content="q"), msg], "steps_used": 1})
    assert out == st.ROUTE_TOOL_NODE


def test_route_after_agent_signal_goes_to_verify_first():
    # 纯信号消息：先走 verify_answer 做收尾；verify 会把 intent 兜底为 ticket_request，
    # route_after_verify 据此转审批。
    msg = AIMessage(
        content="",
        tool_calls=[{"name": "request_maintenance_ticket", "args": {}, "id": "s1"}],
    )
    assert routers.route_after_agent({"messages": [msg], "steps_used": 1}) == st.ROUTE_VERIFY
    assert (
        routers.route_after_verify({"messages": [msg], "intent": st.INTENT_TICKET})
        == st.ROUTE_APPROVAL_SIGNAL
    )


def test_route_after_agent_signal_plus_read_goes_tool_node():
    # 同一轮里既有建单信号又有只读工具：应先执行工具继续收集证据，而不是直接转审批
    msg = AIMessage(
        content="",
        tool_calls=[
            {"name": "request_maintenance_ticket", "args": {}, "id": "s1"},
            {"name": "search_maintenance_docs", "args": {}, "id": "t1"},
        ],
    )
    out = routers.route_after_agent({"messages": [msg], "steps_used": 1})
    assert out == st.ROUTE_TOOL_NODE


def test_route_after_verify_ticket_intent_goes_approval():
    # verify_answer 已把 intent 兜底为 ticket_request（本轮出现过信号）-> 转审批
    state = {"messages": [HumanMessage(content="q")], "steps_used": 2, "intent": st.INTENT_TICKET}
    assert routers.route_after_verify(state) == st.ROUTE_APPROVAL_SIGNAL


def test_route_after_verify_without_signal_ends():
    # intent 非工单（纯咨询）-> 结束
    state = {"messages": [HumanMessage(content="q")], "steps_used": 1, "intent": st.INTENT_CONSULTATION}
    from langgraph.graph import END

    assert routers.route_after_verify(state) == END


def test_route_after_agent_without_tool_calls():
    msg = AIMessage(content="final answer")
    out = routers.route_after_agent({"messages": [msg], "steps_used": 1})
    assert out == st.ROUTE_VERIFY


def test_route_after_agent_respects_max_steps():
    msg = AIMessage(content="", tool_calls=[{"name": "x", "args": {}, "id": "1"}])
    out = routers.route_after_agent({"messages": [msg], "steps_used": 6, "max_steps": 6})
    assert out == st.ROUTE_VERIFY


def test_route_after_approval_approved():
    out = routers.route_after_approval({"approval_decision": {"approved": True}})
    assert out == st.ROUTE_APPROVE


def test_route_after_approval_rejected():
    out = routers.route_after_approval({"approval_decision": {"approved": False}})
    assert out == st.ROUTE_REJECT
