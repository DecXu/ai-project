"""本地 SQLite 存储：维修工单草稿。

单机场景用 sqlite3 即可，无需额外依赖。
"""

import json
import sqlite3
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..config import get_settings

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    equipment_id TEXT NOT NULL,
    fault_code TEXT,
    title TEXT NOT NULL,
    symptoms TEXT DEFAULT '',
    suspected_cause TEXT DEFAULT '',
    suggested_actions TEXT DEFAULT '[]',
    related_docs TEXT DEFAULT '[]',
    priority TEXT DEFAULT 'medium',
    status TEXT DEFAULT 'draft',
    created_at TEXT NOT NULL
);
"""


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["suggested_actions"] = json.loads(data.get("suggested_actions") or "[]")
    data["related_docs"] = json.loads(data.get("related_docs") or "[]")
    return data


class TicketStore:
    def __init__(self, path: Path | str):
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def create(
        self,
        equipment_id: str,
        title: str,
        fault_code: str | None = None,
        symptoms: str = "",
        suspected_cause: str = "",
        suggested_actions: list[str] | None = None,
        related_docs: list[str] | None = None,
        priority: str = "medium",
        status: str = "draft",
    ) -> dict[str, Any]:
        created_at = datetime.now(UTC).isoformat(timespec="seconds")
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO tickets
                    (equipment_id, fault_code, title, symptoms, suspected_cause,
                     suggested_actions, related_docs, priority, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    equipment_id,
                    fault_code,
                    title,
                    symptoms,
                    suspected_cause,
                    json.dumps(suggested_actions or [], ensure_ascii=False),
                    json.dumps(related_docs or [], ensure_ascii=False),
                    priority,
                    status,
                    created_at,
                ),
            )
            ticket_id = cursor.lastrowid
            conn.commit()
        return self.get(ticket_id)

    def get(self, ticket_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tickets WHERE id = ?", (ticket_id,)
            ).fetchone()
        return _row_to_dict(row) if row else None

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tickets ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [_row_to_dict(row) for row in rows]

    def count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM tickets").fetchone()
        return int(row["n"]) if row else 0


@lru_cache(maxsize=8)
def _store_for_path(path: str) -> TicketStore:
    store = TicketStore(path)
    store.init_schema()
    return store


def get_ticket_store() -> TicketStore:
    """按当前配置的 SQLite 路径返回（并缓存）工单存储。"""
    return _store_for_path(str(get_settings().resolved_sqlite_path))
