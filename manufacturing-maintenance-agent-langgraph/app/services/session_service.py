"""会话 / 任务生命周期管理。

把每一次图执行抽象为一个"任务"（task），记录其类型、状态与关联的工单/审批，
配合 Checkpointer 形成"可保存现场、可查询、可恢复"的任务系统。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from ..config import Settings, get_settings
from ..persistence.database import get_connection

# 任务状态
STATUS_CREATED = "created"
STATUS_RUNNING = "running"
STATUS_WAITING_APPROVAL = "waiting_approval"
STATUS_COMPLETED = "completed"
STATUS_REJECTED = "rejected"
STATUS_FAILED = "failed"

_TERMINAL = {STATUS_COMPLETED, STATUS_REJECTED, STATUS_FAILED}


class SessionService:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def _row(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        return dict(row) if row is not None else None

    def create(
        self,
        thread_id: str,
        kind: str = "consultation",
        session_id: str | None = None,
        question: str = "",
        equipment_id: str | None = None,
        fault_code: str | None = None,
        user_id: str = "anonymous",
    ) -> dict[str, Any]:
        with get_connection(self.settings) as conn:
            conn.execute(
                "INSERT INTO tasks(thread_id, session_id, kind, status, question, equipment_id, fault_code, user_id) "
                "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(thread_id) DO UPDATE SET "
                "session_id=excluded.session_id, kind=excluded.kind, question=excluded.question, "
                "equipment_id=excluded.equipment_id, fault_code=excluded.fault_code, "
                "user_id=excluded.user_id, updated_at=CURRENT_TIMESTAMP",
                (
                    thread_id,
                    session_id,
                    kind,
                    STATUS_CREATED,
                    question,
                    equipment_id,
                    fault_code,
                    user_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM tasks WHERE thread_id = ?", (thread_id,)
            ).fetchone()
        return self._row(row) or {}

    def update(self, thread_id: str, **fields: Any) -> dict[str, Any] | None:
        if not fields:
            return self.get(thread_id)
        allowed = {
            "status",
            "question",
            "equipment_id",
            "fault_code",
            "ticket_id",
            "approval_id",
            "user_id",
            "kind",
        }
        pairs = {k: v for k, v in fields.items() if k in allowed}
        if not pairs:
            return self.get(thread_id)
        assignments = ", ".join(f"{k} = ?" for k in pairs)
        values = list(pairs.values()) + [thread_id]
        with get_connection(self.settings) as conn:
            conn.execute(
                f"UPDATE tasks SET {assignments}, updated_at=CURRENT_TIMESTAMP WHERE thread_id = ?",
                values,
            )
        return self.get(thread_id)

    def get(self, thread_id: str) -> dict[str, Any] | None:
        with get_connection(self.settings) as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE thread_id = ?", (thread_id,)
            ).fetchone()
        return self._row(row)

    def list(
        self, status: str | None = None, kind: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        clauses, values = [], []
        if status:
            clauses.append("status = ?")
            values.append(status)
        if kind:
            clauses.append("kind = ?")
            values.append(kind)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        values.append(max(1, min(limit, 200)))
        with get_connection(self.settings) as conn:
            rows = conn.execute(
                f"SELECT * FROM tasks {where} ORDER BY updated_at DESC LIMIT ?", values
            ).fetchall()
        return [dict(r) for r in rows]

    def delete(self, thread_id: str) -> bool:
        with get_connection(self.settings) as conn:
            cur = conn.execute("DELETE FROM tasks WHERE thread_id = ?", (thread_id,))
            return cur.rowcount > 0

    def thread_ids_for_session(self, session_id: str) -> list[str]:
        with get_connection(self.settings) as conn:
            rows = conn.execute(
                "SELECT thread_id FROM tasks WHERE session_id = ?", (session_id,)
            ).fetchall()
        return [r["thread_id"] for r in rows]

    def delete_by_session(self, session_id: str) -> list[str]:
        """删除某会话的全部任务，返回被删除的 thread_id 列表（供调用方清理现场）。"""
        thread_ids = self.thread_ids_for_session(session_id)
        if not thread_ids:
            return []
        with get_connection(self.settings) as conn:
            placeholders = ",".join("?" for _ in thread_ids)
            conn.execute(
                f"DELETE FROM tasks WHERE thread_id IN ({placeholders})", thread_ids
            )
        return thread_ids

    def is_terminal(self, status: str | None) -> bool:
        return status in _TERMINAL

    def count(self) -> int:
        with get_connection(self.settings) as conn:
            return int(conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0])
