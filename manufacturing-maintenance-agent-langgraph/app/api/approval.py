"""审批接口：查询待办、提交审批决策并恢复被暂停的任务。"""

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from ..approval.schemas import ApprovalRequest
from ..approval.service import ApprovalService
from ..graph.maintenance_graph import resume_approval_task
from ..safety import rules as safety
from ..security.audit import list_logs
from ..security.permissions import PermissionDenied

router = APIRouter(prefix="/api", tags=["approval"])


@router.get("/approvals")
def list_approvals(
    status: str | None = Query(default="pending"),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    approvals = ApprovalService().list(status=status, limit=limit)
    return {"count": len(approvals), "approvals": approvals}


@router.get("/approvals/{approval_id}")
def get_approval(approval_id: int) -> dict[str, Any]:
    approval = ApprovalService().get(approval_id)
    if approval is None:
        raise HTTPException(status_code=404, detail=f"审批记录 {approval_id} 不存在")
    return approval


@router.post("/approvals/{approval_id}/decision")
def decide_approval(approval_id: int, request: ApprovalRequest) -> dict[str, Any]:
    """提交审批决策；服务端记录决策并恢复被 interrupt 暂停的任务。"""
    service = ApprovalService()
    try:
        approval, decision = service.decide(approval_id, request)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    resume_payload = {
        "approved": decision.approved,
        "reason": decision.reason,
        "approver": decision.approver,
    }
    try:
        task = resume_approval_task(approval["thread_id"], resume_payload)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"恢复任务失败：{exc}") from exc

    return {"approval": approval, "task": task}


@router.get("/audit")
def read_audit(limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
    logs = list_logs(limit=limit)
    return {"count": len(logs), "logs": logs}


@router.get("/safety/screen")
def safety_screen(question: str = Query(min_length=1)) -> dict[str, Any]:
    """调试用：查看问题当前命中的安全标记。"""
    return {"question": question, **safety.screen_question(question)}
