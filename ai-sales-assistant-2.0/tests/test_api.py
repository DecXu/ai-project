"""API 接口测试：不联网，使用 TestClient 与假 LLM 客户端。"""

from __future__ import annotations

import json

from app.llm_client import LLMResult, UsageInfo


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["version"] == "2.0.0"


def test_create_session(client):
    resp = client.post("/sessions")
    assert resp.status_code == 201
    body = resp.json()
    assert "session_id" in body
    assert "created_at" in body


def test_get_messages_empty(client):
    sid = client.post("/sessions").json()["session_id"]
    resp = client.get(f"/sessions/{sid}/messages")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 0
    assert body["messages"] == []


def test_get_messages_missing_session(client):
    resp = client.get("/sessions/nope/messages")
    assert resp.status_code == 404


def test_delete_session(client):
    sid = client.post("/sessions").json()["session_id"]
    resp = client.delete(f"/sessions/{sid}")
    assert resp.status_code == 200
    assert resp.json()["deleted"] is True
    # 再次删除应 404
    assert client.delete(f"/sessions/{sid}").status_code == 404


def test_chat_plain(client, app):
    app.state.llm_client.responses = [
        LLMResult(
            content="你好，我是助手。",
            model_alias="flash",
            model="qwen3.8-flash",
            usage=UsageInfo(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        )
    ]
    sid = client.post("/sessions").json()["session_id"]
    resp = client.post("/chat", json={"session_id": sid, "message": "你好"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["content"] == "你好，我是助手。"
    assert body["usage"]["total_tokens"] == 15
    assert body["cost"]["currency"] == "CNY"


def test_chat_missing_session(client):
    resp = client.post("/chat", json={"session_id": "nope", "message": "hi"})
    assert resp.status_code == 404


def test_chat_stream(client, app):
    app.state.llm_client.responses = [
        LLMResult(
            content="流式回答。",
            model_alias="flash",
            model="qwen3.8-flash",
            usage=UsageInfo(prompt_tokens=8, completion_tokens=4, total_tokens=12),
        )
    ]
    sid = client.post("/sessions").json()["session_id"]
    resp = client.post("/chat/stream", json={"session_id": sid, "message": "你好"})
    assert resp.status_code == 200
    lines = [line for line in resp.text.splitlines() if line.strip()]
    events = [json.loads(line) for line in lines]
    types = [e["type"] for e in events]
    assert "delta" in types
    assert types[-1] == "final"
    assert events[-1]["data"]["content"] == "流式回答。"


def test_chat_stream_missing_session(client):
    resp = client.post("/chat/stream", json={"session_id": "nope", "message": "hi"})
    assert resp.status_code == 200
    events = [json.loads(line) for line in resp.text.splitlines() if line.strip()]
    assert events[0]["type"] == "error"
