"""会话管理：SQLite 持久化 + 多会话隔离 + 上下文裁剪。

设计要点（复用旧项目 session_service.py 思路，并加入上下文控制）：
- 每个会话独立 session_id，sessions / messages 两张表靠 session_id 隔离；
- 所有 SQL 均为参数化查询，杜绝注入；
- 每个操作自开连接，避免多线程共享连接问题；
- 服务重启后数据仍在（SQLite 落盘）；
- get_history 支持 max_turns 裁剪，只保留最近 N 轒对话，控制 Prompt 长度与 Token 成本。
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path

DEFAULT_DB_PATH = "data/sessions.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_session ON messages (session_id);
"""


def build_context(messages: list[dict], max_turns: int) -> list[dict]:
    """把原始消息列表裁剪为上下文。

    保留全部 system 消息，以及最近 max_turns 轮（user+assistant）的非 system 消息。
    """
    system_messages = [m for m in messages if m["role"] == "system"]
    chat_messages = [m for m in messages if m["role"] != "system"]
    return system_messages + chat_messages[-(max_turns * 2) :]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class SessionService:
    """基于 SQLite 的会话存储。每个方法独立打开连接，参数化查询。"""

    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    # ---- 会话 ----
    def create_session(self) -> dict[str, str]:
        """创建一个新会话，返回 session_id 与创建时间。"""
        session_id = uuid.uuid4().hex
        created_at = _now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions (session_id, created_at) VALUES (?, ?)",
                (session_id, created_at),
            )
        return {"session_id": session_id, "created_at": created_at}

    def session_exists(self, session_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
        return row is not None

    # ---- 消息 ----
    def save_message(self, session_id: str, role: str, content: str) -> dict:
        """保存一条消息（user / assistant / tool / system）。"""
        created_at = _now()
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO messages (session_id, role, content, created_at) "
                "VALUES (?, ?, ?, ?)",
                (session_id, role, content, created_at),
            )
            message_id = cursor.lastrowid
        return {
            "id": message_id,
            "session_id": session_id,
            "role": role,
            "content": content,
            "created_at": created_at,
        }

    def get_history(self, session_id: str, max_turns: int | None = None) -> list[dict]:
        """按 session_id 读取历史；max_turns 给定时用 build_context 裁剪。"""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content, created_at FROM messages "
                "WHERE session_id = ? ORDER BY id ASC",
                (session_id,),
            ).fetchall()
        messages = [
            {
                "role": row["role"],
                "content": row["content"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]
        if max_turns is not None:
            messages = build_context(messages, max_turns)
        return messages

    # ---- 删除 ----
    def clear_session(self, session_id: str) -> bool:
        """删除该会话及其全部消息；只影响这一个 session，返回是否存在过。"""
        with self._connect() as conn:
            conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            cursor = conn.execute(
                "DELETE FROM sessions WHERE session_id = ?", (session_id,)
            )
            existed = cursor.rowcount > 0
        return existed
