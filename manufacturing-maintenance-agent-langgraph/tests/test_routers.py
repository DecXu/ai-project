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


def test_route_after_agent_signal_goes_approval():
    msg = AIMessage(
        content="",
        tool_calls=[{"name": "request_maintenance_ticket", "args": {}, "id": "s1"}],
    )
    out = routers.route_after_agent({"messages": [msg], "steps_used": 1})
    assert out == st.ROUTE_APPROVAL_SIGNAL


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
