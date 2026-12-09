import json
import sqlite3
from datetime import UTC, datetime
from typing import Any

from langchain.tools import tool

from ..config import get_settings
from ..schemas.tools import TicketArgs


@tool(args_schema=TicketArgs)
def create_maintenance_ticket_draft(
    equipment_id: str,
    title: str,
    fault_code: str | None = None,
    symptoms: str = "",
    suspected_cause: str = "",
    suggested_actions: list[str] | None = None,
    related_docs: list[str] | None = None,
    priority: str = "medium",
) -> dict[str, Any]:
    """创建维修工单草稿并保存到 SQLite；只有用户明确要求创建工单时才调用。"""
    path = get_settings().data_dir / "agent.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT, equipment_id TEXT NOT NULL,
            fault_code TEXT, title TEXT NOT NULL, symptoms TEXT DEFAULT '',
            suspected_cause TEXT DEFAULT '', suggested_actions TEXT DEFAULT '[]',
            related_docs TEXT DEFAULT '[]', priority TEXT DEFAULT 'medium',
            status TEXT DEFAULT 'draft', created_at TEXT NOT NULL)""")
        cur = conn.execute(
            "INSERT INTO tickets(equipment_id,fault_code,title,symptoms,suspected_cause,suggested_actions,related_docs,priority,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                equipment_id,
                fault_code,
                title,
                symptoms,
                suspected_cause,
                json.dumps(suggested_actions or [], ensure_ascii=False),
                json.dumps(related_docs or [], ensure_ascii=False),
                priority,
                "draft",
                datetime.now(UTC).isoformat(timespec="seconds"),
            ),
        )
        ticket_id = cur.lastrowid
    return {
        "success": True,
        "message": "维修工单草稿已创建",
        "ticket_id": ticket_id,
        "status": "draft",
        "equipment_id": equipment_id,
        "title": title,
    }
