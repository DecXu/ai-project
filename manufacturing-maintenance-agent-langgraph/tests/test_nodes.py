"""图节点单元测试。"""

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.graph import nodes
from app.graph import state as st


def test_safety_gate_blocks_risky_terms():
    out = nodes.safety_gate({"question": "VMC-01 报警，直接短接联锁跳过", "intent": st.INTENT_CONSULTATION})
    assert out["safety_blocked"] is True
    assert out["safety_flags"]


def test_safe_response_refuses_and_flags():
    out = nodes.safe_response({"safety_flags": ["旁路"], "question": "旁路联锁"})
    assert out["safety_blocked"] is True
    assert "危险" in out["answer"] or "违规" in out["answer"]


def test_ask_clarification_sets_answer():
    out = nodes.ask_clarification({"question": "在吗"})
    assert out["answer"]
    assert out["clarification_question"]


def test_verify_answer_collects_citations_and_appends_loto():
    msgs = [
        HumanMessage(content="VMC-01 V101 维修怎么处理"),
        AIMessage(content="", tool_calls=[{"name": "x", "args": {}, "id": "t1"}]),
        ToolMessage(
            content='{"results":[{"doc_id":"FC-001","page":1,"content":"V101 主轴过载","score":0.9}]}',
            tool_call_id="t1",
        ),
        AIMessage(content="V101 为主轴驱动过载报警，需停机排查。"),
    ]
    out = nodes.verify_answer({"messages": msgs, "question": "VMC-01 V101 维修怎么处理", "intent": st.INTENT_CONSULTATION})
    assert out["citations"][0]["doc_id"] == "FC-001"
    assert "LOTO" in out["answer"] or "挂牌" in out["answer"]
    assert out["verified"] is True


def test_verify_answer_no_citations_not_verified():
    msgs = [HumanMessage(content="hi"), AIMessage(content="没有相关依据。")]
    out = nodes.verify_answer({"messages": msgs, "question": "VMC-99 X999 报警", "intent": st.INTENT_CONSULTATION})
    assert out["citations"] == []
    assert out["verified"] is False


def test_agent_node_increments_steps(monkeypatch):
    fake = AIMessage(content="answer")
    monkeypatch.setattr(
        "app.graph.nodes.build_tool_model",
        lambda tools, alias=None, settings=None: type("M", (), {"invoke": lambda self, m: fake})(),
    )
    out = nodes.agent_node({"messages": [HumanMessage(content="q")], "steps_used": 0})
    assert out["steps_used"] == 1
    assert isinstance(out["messages"][0], AIMessage)


def test_draft_maintenance_ticket_heuristic(patch_draft_fallback):
    out = nodes.draft_maintenance_ticket(
        {
            "question": "VMC-01 V101 主轴过载",
            "equipment_id": "VMC-01",
            "fault_code": "V101",
            "retrieved_docs": [
                {"doc_id": "FC-001", "doc_type": "fault_code", "content": "V101 主轴驱动过载报警"},
                {"doc_id": "MT-001", "doc_type": "repair", "content": "停机并执行 LOTO"},
            ],
        }
    )
    draft = out["ticket_draft"]
    assert draft["equipment_id"] == "VMC-01"
    assert draft["fault_code"] == "V101"
    assert "FC-001" in draft["related_docs"]
    assert draft["priority"] == "high"


def test_agent_tools_signal_toggle():
    read_only = nodes.agent_tools(False)
    assert nodes.TICKET_SIGNAL_TOOL not in read_only
    with_signal = nodes.agent_tools(True)
    assert nodes.TICKET_SIGNAL_TOOL in with_signal
    # 可绑定集合里只有只读检索 + 建单意图信号，不存在可直接落库的写库工具
    names = {getattr(t, "name", "") for t in with_signal}
    assert "request_maintenance_ticket" in names


def test_human_approval_uses_interrupt(monkeypatch):
    captured = {}

    def fake_interrupt(payload):
        captured["payload"] = payload
        return {"approved": True, "reason": "ok", "approver": "张工"}

    monkeypatch.setattr("app.graph.nodes.interrupt", fake_interrupt)
    out = nodes.human_approval({"approval_payload": {"ticket_id": 1}, "ticket_id": 1})
    assert captured["payload"]["ticket_id"] == 1
    assert out["approval_status"] == "approved"
    assert out["approval_decision"]["approver"] == "张工"
