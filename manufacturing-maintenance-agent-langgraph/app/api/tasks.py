"""任务接口：启动审批任务、查询任务现场（可保存 / 可恢复）。"""

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from ..graph.maintenance_graph import get_task_state, start_approval_task
from ..schemas.maintenance import TaskResponse, TaskStartRequest
from ..services.session_service import SessionService

router = APIRouter(prefix="/api", tags=["tasks"])


@router.post("/tasks", response_model=TaskResponse)
def create_task(payload: TaskStartRequest) -> dict[str, Any]:
    """启动一个工单审批任务：执行到人工审批节点后暂停，返回现场信息。"""
    try:
        return start_approval_task(
            question=payload.question,
            thread_id=payload.thread_id,
            equipment_id=payload.equipment_id,
            fault_code=payload.fault_code,
            user_id=payload.user_id,
            alias=payload.model,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"任务启动失败：{exc}") from exc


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
