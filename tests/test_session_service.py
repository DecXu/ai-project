"""会话服务单元测试：不开服务，直接对 SessionService 断言。"""

import os

from session_service import SessionService, build_context

DB_PATH = "tests/test_sessions.db"


def _cleanup():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)


def test_create_session_returns_unique_ids():
    _cleanup()
    svc = SessionService(DB_PATH)
    s1 = svc.create_session()
    s2 = svc.create_session()
    assert s1["session_id"] != s2["session_id"]
    assert "created_at" in s1


def test_save_and_get_history_isolation():
    _cleanup()
    svc = SessionService(DB_PATH)
    a = svc.create_session()["session_id"]
    b = svc.create_session()["session_id"]

    svc.save_message(a, "user", "你好")
    svc.save_message(a, "assistant", "你好！")
    svc.save_message(b, "user", "b的问题")

    ha = svc.get_history(a)
    hb = svc.get_history(b)

    assert [m["content"] for m in ha] == ["你好", "你好！"]
    assert [m["content"] for m in hb] == ["b的问题"]


def test_clear_session_does_not_affect_other():
    _cleanup()
    svc = SessionService(DB_PATH)
    a = svc.create_session()["session_id"]
    b = svc.create_session()["session_id"]
    svc.save_message(a, "user", "a消息")
    svc.save_message(b, "user", "b消息")

    assert svc.clear_session(a) is True
    assert svc.get_history(a) == []
    assert [m["content"] for m in svc.get_history(b)] == ["b消息"]
    assert svc.session_exists(b)


def test_persistence_across_service_instances():
    _cleanup()
    svc1 = SessionService(DB_PATH)
    sid = svc1.create_session()["session_id"]
    svc1.save_message(sid, "user", "持久化测试")

    svc2 = SessionService(DB_PATH)  # 模拟重启
    hist = svc2.get_history(sid)
    assert [m["content"] for m in hist] == ["持久化测试"]


def test_build_context_keeps_system_and_trims():
    msgs = [
        {"role": "system", "content": "你是助手"},
        {"role": "user", "content": "q1"},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": "q2"},
        {"role": "assistant", "content": "a2"},
        {"role": "user", "content": "q3"},
    ]
    ctx = build_context(msgs, max_turns=1)
    contents = [m["content"] for m in ctx]
    assert contents[0] == "你是助手"
    assert contents[-1] == "q3"
    # 只保留最近 1 轮（2 条）+ system
    assert len(ctx) == 3


def test_clear_nonexistent_returns_false():
    _cleanup()
    svc = SessionService(DB_PATH)
    assert svc.clear_session("no-such-id") is False
    _cleanup()
