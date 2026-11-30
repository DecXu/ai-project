"""会话服务测试：不联网，使用临时 SQLite。"""

from __future__ import annotations

from app.services.session_service import build_context


def test_create_and_get_session(session_service):
    created = session_service.create_session()
    sid = created["session_id"]
    assert session_service.session_exists(sid) is True
    assert session_service.session_exists("nonexistent") is False


def test_save_and_get_history(session_service):
    sid = session_service.create_session()["session_id"]
    session_service.save_message(sid, "user", "你好")
    session_service.save_message(sid, "assistant", "你好！有什么可以帮你的？")

    history = session_service.get_history(sid)
    assert len(history) == 2
    assert history[0]["role"] == "user"
    assert history[0]["content"] == "你好"
    assert history[1]["role"] == "assistant"


def test_delete_session(session_service):
    sid = session_service.create_session()["session_id"]
    assert session_service.clear_session(sid) is True
    assert session_service.session_exists(sid) is False
    assert session_service.clear_session(sid) is False


def test_build_context_keeps_system_and_recent_turns():
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "u1"},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": "u2"},
        {"role": "assistant", "content": "a2"},
        {"role": "user", "content": "u3"},
        {"role": "assistant", "content": "a3"},
    ]
    ctx = build_context(messages, max_turns=2)
    assert ctx[0]["role"] == "system"
    assert ctx[1:] == [
        {"role": "user", "content": "u2"},
        {"role": "assistant", "content": "a2"},
        {"role": "user", "content": "u3"},
        {"role": "assistant", "content": "a3"},
    ]
