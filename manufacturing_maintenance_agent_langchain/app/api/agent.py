from typing import Any

from fastapi import APIRouter, HTTPException

from ..agent.langchain.agent import run_turn
from ..config import get_settings
from ..schemas.maintenance import AgentRequest, AgentResponse, HealthResponse
from ..services.session_service import SessionService

router = APIRouter(prefix="/api", tags=["agent"])


@router.post("/agent/run", response_model=AgentResponse)
def run_agent(payload: AgentRequest) -> dict[str, Any]:
    try:
        result = run_turn(
            question=payload.question,
            session_id=payload.session_id,
            alias=payload.model,
            max_steps=payload.max_steps,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Agent 运行失败：{exc}") from exc
    result.pop("messages", None)
    return result


@router.delete("/agent/sessions/{session_id}")
def clear_session(session_id: str) -> dict[str, Any]:
    deleted = SessionService().delete(session_id)
    return {"session_id": session_id, "deleted": deleted}


@router.get("/health", response_model=HealthResponse)
def health() -> dict[str, Any]:
    settings = get_settings()
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.app_version,
        "session_count": SessionService().count(),
    }
