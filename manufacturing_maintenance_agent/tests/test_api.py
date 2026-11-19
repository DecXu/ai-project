"""FastAPI 接口测试（注入假控制器，无网络）。"""

from app.agent.state import AgentResult, AgentState
from fastapi.testclient import TestClient

from app.main import app


class _FakeController:
    def __init__(self, *args, **kwargs):
        pass

    def run(self, question, model=None, max_steps=None):
        state = AgentState(question=question)
        state.steps_used = 1
        state.citations = [
            {
                "doc_id": "FC-001",
                "page": 1,
                "equipment_id": "VMC-01",
                "doc_type": "fault_code",
                "section": "故障代码速查表",
                "content": "V101 主轴驱动过载报警",
                "score": 0.9,
                "is_simulated": True,
            }
        ]
        return AgentResult(
            answer="V101 为主轴驱动过载报警（FC-001 第1页）。",
            state=state,
            model_alias="flash",
            model="qwen3.8-flash",
            usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            latency_ms=3,
        )


def test_health():
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["tool_count"] == 4


def test_list_tools():
    client = TestClient(app)
    resp = client.get("/api/agent/tools")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 4
    names = {tool["name"] for tool in body["tools"]}
    assert names == {
        "get_equipment_profile",
        "lookup_fault_code",
        "search_maintenance_docs",
        "create_maintenance_ticket_draft",
    }


def test_run_endpoint(monkeypatch):
    monkeypatch.setattr("app.api.agent.AgentController", _FakeController)
    client = TestClient(app)
    resp = client.post("/api/agent/run", json={"question": "VMC-01 V101 报警原因？"})
    assert resp.status_code == 200
    body = resp.json()
    assert "V101" in body["answer"]
    assert body["citations"][0]["doc_id"] == "FC-001"
    assert body["model_alias"] == "flash"


def test_run_endpoint_rejects_empty_question():
    client = TestClient(app)
    resp = client.post("/api/agent/run", json={"question": ""})
    assert resp.status_code == 422


def test_tickets_endpoint_after_create():
    from app.storage.database import get_ticket_store

    store = get_ticket_store()
    store.create(equipment_id="VMC-01", title="测试工单", fault_code="V101")

    client = TestClient(app)
    resp = client.get("/api/tickets")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] >= 1
    assert any(t["title"] == "测试工单" for t in body["tickets"])
