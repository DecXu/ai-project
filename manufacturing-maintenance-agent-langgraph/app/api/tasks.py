"""任务接口：查询任务现场（可保存 / 可恢复）。"""

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from ..graph.maintenance_graph import get_task_state
from ..services.session_service import SessionService

router = APIRouter(prefix="/api", tags=["tasks"])


@router.get("/tasks")
def list_tasks(
    status: str | None = Query(default=None),
    kind: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    tasks = SessionService().list(status=status, kind=kind, limit=limit)
    return {"count": len(tasks), "tasks": tasks}


@router.get("/tasks/{thread_id}")
def read_task(
    thread_id: str,
    kind: str = Query(default="ticket_approval"),
) -> dict[str, Any]:
    meta = SessionService().get(thread_id)
    if meta is None:
        raise HTTPException(status_code=404, detail=f"任务 {thread_id} 不存在")
    try:
        snapshot = get_task_state(thread_id, kind=meta.get("kind", kind))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"读取任务现场失败：{exc}") from exc
    return {"task": meta, "snapshot": snapshot}


@router.delete("/tasks/{thread_id}")
def delete_task(thread_id: str) -> dict[str, Any]:
    deleted = SessionService().delete(thread_id)
    return {"thread_id": thread_id, "deleted": deleted}
