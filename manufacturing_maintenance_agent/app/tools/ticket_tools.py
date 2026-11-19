"""维修工单工具：把排查结论落成本地 SQLite 的工单草稿。"""

from typing import Any

from ..storage.database import get_ticket_store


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
    """生成一张维修工单草稿并写入本地 SQLite。"""
    store = get_ticket_store()
    ticket = store.create(
        equipment_id=equipment_id,
        title=title,
        fault_code=fault_code,
        symptoms=symptoms,
        suspected_cause=suspected_cause,
        suggested_actions=suggested_actions or [],
        related_docs=related_docs or [],
        priority=priority,
    )
    return {
        "success": True,
        "message": "维修工单草稿已创建",
        "ticket": ticket,
    }
