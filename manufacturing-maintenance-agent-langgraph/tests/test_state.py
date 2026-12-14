"""状态定义与 intake 抽取的单元测试。"""

from langgraph.graph.message import add_messages

from app.graph import nodes
from app.graph import state as st


def test_route_constants_unique():
    routes = {
        st.ROUTE_SAFE_RESPONSE,
        st.ROUTE_AGENT,
        st.ROUTE_TOOL_NODE,
        st.ROUTE_VERIFY,
        st.ROUTE_APPROVAL_SIGNAL,
        st.ROUTE_APPROVE,
        st.ROUTE_REJECT,
    }
    assert len(routes) == 7


def test_messages_uses_add_messages_reducer():
    reducer = st.MaintenanceState.__annotations__["messages"]
    assert getattr(reducer, "__metadata__", None) == (add_messages,)


def test_extract_equipment_and_fault():
    eq, fc = nodes.extract_equipment_and_fault("VMC-01 出现 v101 报警")
    assert eq == "VMC-01"
    assert fc == "V101"

    eq2, fc2 = nodes.extract_equipment_and_fault("空压机排气温度高怎么办")
    assert eq2 is None
    assert fc2 is None
