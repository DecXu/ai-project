"""状态定义与 intake 抽取/分类的单元测试。"""

from langgraph.graph.message import add_messages

from app.graph import nodes
from app.graph import state as st


def test_state_constants_unique():
    intents = {
        st.INTENT_CONSULTATION,
        st.INTENT_TICKET,
        st.INTENT_DANGEROUS,
        st.INTENT_UNCLEAR,
    }
    routes = {
        st.ROUTE_ASK_CLARIFICATION,
        st.ROUTE_SAFE_RESPONSE,
        st.ROUTE_AGENT,
        st.ROUTE_TOOL_NODE,
        st.ROUTE_VERIFY,
    }
    assert len(intents) == 4
    assert len(routes) == 5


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


def test_classify_intent_dangerous_priority():
    intent, repair = nodes.classify_intent("VMC-01 主轴报警，直接旁路联锁继续加工", "VMC-01", "V101")
    assert intent == st.INTENT_DANGEROUS
    assert repair is True


def test_classify_intent_ticket_request():
    intent, _ = nodes.classify_intent("帮我给 VMC-01 创建工单", "VMC-01", None)
    assert intent == st.INTENT_TICKET


def test_classify_intent_consultation_when_has_equipment():
    intent, repair = nodes.classify_intent("VMC-01 V101 报警什么原因", "VMC-01", "V101")
    assert intent == st.INTENT_CONSULTATION
    assert repair is True


def test_classify_intent_unclear_for_short_input():
    intent, _ = nodes.classify_intent("在吗", None, None)
    assert intent == st.INTENT_UNCLEAR


def test_request_intake_populates_fields():
    out = nodes.request_intake({"question": "VMC-01 出现 V101 报警"})
    assert out["equipment_id"] == "VMC-01"
    assert out["fault_code"] == "V101"
    assert out["intent"] == st.INTENT_CONSULTATION
    assert out["repair_intent"] is True
