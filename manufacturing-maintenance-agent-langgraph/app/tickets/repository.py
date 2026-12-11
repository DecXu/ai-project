"""工单数据访问层：对 tickets 表的读写。"""

import json
from typing import Any

from ..config import Settings, get_settings
from ..persistence.database import get_connection
from .schemas import TicketDraft


def _deserialize(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["suggested_actions"] = json.loads(data.get("suggested_actions") or "[]")
    data["related_docs"] = json.loads(data.get("related_docs") or "[]")
    return data


class TicketRepository:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def create(
        self, draft: TicketDraft, thread_id: str | None, created_by: str, status: str
    ) -> dict[str, Any]:
        with get_connection(self.settings) as conn:
            cur = conn.execute(
                "INSERT INTO tickets(thread_id, equipment_id, fault_code, title, symptoms, "
                "suspected_cause, suggested_actions, related_docs, priority, status, created_by) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    thread_id,
                    draft.equipment_id,
                    draft.fault_code,
                    draft.title,
                    draft.symptoms,
                    draft.suspected_cause,
                    json.dumps(draft.suggested_actions, ensure_ascii=False),
                    json.dumps(draft.related_docs, ensure_ascii=False),
                    draft.priority,
                    status,
                    created_by,
                ),
            )
            ticket_id = cur.lastrowid
            row = conn.execute(
                "SELECT * FROM tickets WHERE id = ?", (ticket_id,)
            ).fetchone()
        return _deserialize(row)

    def get(self, ticket_id: int) -> dict[str, Any] | None:
        with get_connection(self.settings) as conn:
            row = conn.execute(
                "SELECT * FROM tickets WHERE id = ?", (ticket_id,)
            ).fetchone()
        return _deserialize(row) if row else None

    def list(self, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        values: list[Any] = []
        where = ""
        if status:
            where = "WHERE status = ?"
            values.append(status)
        values.append(max(1, min(limit, 200)))
        with get_connection(self.settings) as conn:
            rows = conn.execute(
                f"SELECT * FROM tickets {where} ORDER BY id DESC LIMIT ?", values
            ).fetchall()
        return [_deserialize(r) for r in rows]

    def set_status(self, ticket_id: int, status: str) -> dict[str, Any] | None:
        with get_connection(self.settings) as conn:
            conn.execute(
                "UPDATE tickets SET status = ?, updated_at=CURRENT_TIMESTAMP WHERE id = ?",
                (status, ticket_id),
            )
            row = conn.execute(
                "SELECT * FROM tickets WHERE id = ?", (ticket_id,)
            ).fetchone()
        return _deserialize(row) if row else None
