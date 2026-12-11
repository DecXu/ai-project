"""审批领域模型。"""

from typing import Literal

from pydantic import BaseModel, Field

ApprovalStatus = Literal["pending", "approved", "rejected"]


class ApprovalDecision(BaseModel):
    """一次人工审批的决策结果（也是图恢复时 resume 的 payload）。"""

    approved: bool = Field(description="是否批准")
    reason: str = Field(default="", description="审批意见/拒绝原因")
    approver: str = Field(default="anonymous", description="审批人")


class Approval(BaseModel):
    id: int
    thread_id: str
    ticket_id: int | None = None
    status: ApprovalStatus = "pending"
    payload: dict = {}
    requested_by: str = "agent"
    decided_by: str | None = None
    reason: str = ""
    created_at: str = ""
    decided_at: str | None = None


class ApprovalRequest(BaseModel):
    """提交审批决策的请求体。"""

    approved: bool
    reason: str = Field(default="", max_length=1000)
    approver: str = Field(default="anonymous", max_length=100)
    role: str = Field(default="maintenance_approver", max_length=50)
