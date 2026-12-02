"""SQLite 会话历史存储。

对话状态由应用显式加载/保存；消息本身使用 LangChain BaseMessage 序列化，
方便学习消息类型与持久化边界。"""

import json
import sqlite3

from langchain_core.messages import messages_from_dict, messages_to_dict

from ..config import Settings, get_settings


class SessionService:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.path = self.settings.resolved_session_db_path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS sessions (session_id TEXT PRIMARY KEY, messages TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )

    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def load(self, session_id: str) -> list:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT messages FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
        if not row:
            return []
        return messages_from_dict(json.loads(row["messages"]))

    def save(self, session_id: str, messages: list) -> None:
        payload = json.dumps(messages_to_dict(messages), ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions(session_id, messages) VALUES(?, ?) "
                "ON CONFLICT(session_id) DO UPDATE SET messages=excluded.messages, updated_at=CURRENT_TIMESTAMP",
                (session_id, payload),
            )

    def delete(self, session_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM sessions WHERE session_id = ?", (session_id,)
            )
            return cursor.rowcount > 0

    def count(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0])
