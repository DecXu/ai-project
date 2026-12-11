"""审批业务逻辑：创建审批记录、查询待办、提交决策并返回可恢复的 resume 负载。"""

from typing import Any

from ..config import Settings, get_settings
from ..security import audit
from ..security.permissions import require
from .repository import ApprovalRepository
from .schemas import ApprovalDecision, ApprovalRequest


class ApprovalService:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.repo = ApprovalRepository(self.settings)

    def create(
        self,
        thread_id: str,
        ticket_id: int | None,
        payload: dict[str, Any],
        requested_by: str = "agent",
    ) -> dict[str, Any]:
        approval = self.repo.create(thread_id, ticket_id, payload, requested_by)
        audit.record(
            "approval.created",
            target=str(approval["id"]),
            actor=requested_by,
            detail={"thread_id": thread_id, "ticket_id": ticket_id},
            settings=self.settings,
        )
        return approval

    def get(self, approval_id: int) -> dict[str, Any] | None:
        return self.repo.get(approval_id)

    def get_pending_by_thread(self, thread_id: str) -> dict[str, Any] | None:
        return self.repo.get_pending_by_thread(thread_id)

    def list(self, status: str | None = "pending", limit: int = 50) -> list[dict[str, Any]]:
        return self.repo.list(status, limit)

    def decide(
        self, approval_id: int, request: ApprovalRequest
    ) -> tuple[dict[str, Any], ApprovalDecision]:
        """校验权限 -> 记录决策 -> 返回 (审批记录, resume 负载)。

        决策只落在这里（审批记录 + 审计）；**工单状态由图的 approve/reject 节点在
        resume 时应用**（单一真相源），避免"审批层 + 图节点"双重写库。
        对相同决策的重复提交保持幂等，便于 resume 失败后重试。
        """
        approval = self.repo.get(approval_id)
        if approval is None:
            raise LookupError(f"审批记录 {approval_id} 不存在")

        action = "approve" if request.approved else "reject"
        require(request.role, action)

        expected_status = "approved" if request.approved else "rejected"
        if approval["status"] == "pending":
            updated = self.repo.decide(
                approval_id, request.approved, request.approver, request.reason
            )
            audit.record(
                f"approval.{action}d" if request.approved else "approval.rejected",
                target=str(approval_id),
                actor=request.approver,
                detail={
                    "thread_id": approval["thread_id"],
                    "ticket_id": approval.get("ticket_id"),
                    "reason": request.reason,
                },
                settings=self.settings,
            )
        elif approval["status"] == expected_status:
            # 幂等：同一决策重复提交（例如上次 resume 失败后重试），直接沿用
            updated = approval
        else:
            raise ValueError(
                f"审批记录 {approval_id} 已处理（当前状态 {approval['status']}）"
            )

        decision = ApprovalDecision(
            approved=request.approved,
            reason=request.reason,
            approver=request.approver,
        )
        return updated or approval, decision
