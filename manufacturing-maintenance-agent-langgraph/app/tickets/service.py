"""工单业务逻辑：草稿创建、状态流转（提交审批 / 批准 / 拒绝）。"""

from typing import Any

from ..config import Settings, get_settings
from .repository import TicketRepository
from .schemas import TicketDraft


class TicketService:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.repo = TicketRepository(self.settings)

    def create_draft(
        self, draft: TicketDraft, thread_id: str | None = None, created_by: str = "agent"
    ) -> dict[str, Any]:
        return self.repo.create(draft, thread_id, created_by, status="draft")

    def submit_for_approval(self, ticket_id: int) -> dict[str, Any] | None:
        return self.repo.set_status(ticket_id, "pending_approval")

    def approve(self, ticket_id: int) -> dict[str, Any] | None:
        return self.repo.set_status(ticket_id, "approved")

    def reject(self, ticket_id: int) -> dict[str, Any] | None:
        return self.repo.set_status(ticket_id, "rejected")

    def get(self, ticket_id: int) -> dict[str, Any] | None:
        return self.repo.get(ticket_id)

    def list(self, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return self.repo.list(status, limit)
