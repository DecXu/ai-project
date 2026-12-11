"""审批数据访问层：对 approvals 表的读写。"""

import json
from typing import Any

from ..config import Settings, get_settings
from ..persistence.database import get_connection


def _deserialize(row: Any) -> dict[str, Any]:
    data = dict(row)
    try:
        data["payload"] = json.loads(data.get("payload") or "{}")
    except (TypeError, ValueError):
        data["payload"] = {}
    return data


class ApprovalRepository:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def create(
        self,
        thread_id: str,
        ticket_id: int | None,
        payload: dict[str, Any],
        requested_by: str = "agent",
    ) -> dict[str, Any]:
        with get_connection(self.settings) as conn:
            cur = conn.execute(
                "INSERT INTO approvals(thread_id, ticket_id, status, payload, requested_by) "
                "VALUES(?,?,?,?,?)",
                (
                    thread_id,
                    ticket_id,
                    "pending",
                    json.dumps(payload, ensure_ascii=False, default=str),
                    requested_by,
                ),
            )
            approval_id = cur.lastrowid
            row = conn.execute(
                "SELECT * FROM approvals WHERE id = ?", (approval_id,)
            ).fetchone()
        return _deserialize(row)

    def get(self, approval_id: int) -> dict[str, Any] | None:
        with get_connection(self.settings) as conn:
            row = conn.execute(
                "SELECT * FROM approvals WHERE id = ?", (approval_id,)
            ).fetchone()
        return _deserialize(row) if row else None

    def get_pending_by_thread(self, thread_id: str) -> dict[str, Any] | None:
        with get_connection(self.settings) as conn:
            row = conn.execute(
                "SELECT * FROM approvals WHERE thread_id = ? AND status = 'pending' "
                "ORDER BY id DESC LIMIT 1",
                (thread_id,),
            ).fetchone()
        return _deserialize(row) if row else None

    def list(
        self, status: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        values: list[Any] = []
        where = ""
        if status:
            where = "WHERE status = ?"
            values.append(status)
        values.append(max(1, min(limit, 200)))
        with get_connection(self.settings) as conn:
            rows = conn.execute(
                f"SELECT * FROM approvals {where} ORDER BY id DESC LIMIT ?", values
            ).fetchall()
        return [_deserialize(r) for r in rows]

    def decide(
        self, approval_id: int, approved: bool, decided_by: str, reason: str
    ) -> dict[str, Any] | None:
        status = "approved" if approved else "rejected"
        with get_connection(self.settings) as conn:
            conn.execute(
                "UPDATE approvals SET status = ?, decided_by = ?, reason = ?, "
                "decided_at = CURRENT_TIMESTAMP WHERE id = ?",
                (status, decided_by, reason, approval_id),
            )
            row = conn.execute(
                "SELECT * FROM approvals WHERE id = ?", (approval_id,)
            ).fetchone()
        return _deserialize(row) if row else None
