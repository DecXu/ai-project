"""咨询问答接口 + 健康检查。"""

from typing import Any

from fastapi import APIRouter, HTTPException

from ..config import get_settings
from ..graph.maintenance_graph import run_entry
from ..persistence.checkpointer import get_checkpointer
from ..schemas.maintenance import AgentRequest, AgentResponse, HealthResponse
from ..services.memory_service import SessionMemoryService
from ..services.session_service import SessionService

router = APIRouter(prefix="/api", tags=["agent"])


@router.post("/agent/run", response_model=AgentResponse)
def run_agent(payload: AgentRequest) -> dict[str, Any]:
    """统一入口：一个问题自动分流到咨询问答 / 工单审批（可能暂停等待审批）。"""
    try:
        return run_entry(
            question=payload.question,
            session_id=payload.session_id,
            user_id=payload.user_id,
            alias=payload.model,
            max_steps=payload.max_steps,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Agent 运行失败：{exc}") from exc


@router.delete("/agent/sessions/{session_id}")
def clear_session(session_id: str) -> dict[str, Any]:
    """清除会话：记忆 + 该会话下所有任务的执行现场与任务记录。"""
    thread_ids = SessionService().delete_by_session(session_id)
    deleted_memory = SessionMemoryService().clear(session_id)
    checkpointer = get_checkpointer()
    for thread_id in thread_ids:
        try:
            checkpointer.delete_thread(thread_id)
        except Exception:  # noqa: BLE001
            pass
    return {
        "session_id": session_id,
        "deleted_threads": thread_ids,
        "deleted": bool(thread_ids) or deleted_memory,
    }


@router.get("/health", response_model=HealthResponse)
def health() -> dict[str, Any]:
    settings = get_settings()
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.app_version,
        "task_count": SessionService().count(),
    }
