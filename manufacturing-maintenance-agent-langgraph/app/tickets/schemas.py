"""工单领域模型。"""

from typing import Literal

from pydantic import BaseModel, Field

Priority = Literal["low", "medium", "high", "urgent"]
TicketStatus = Literal["draft", "pending_approval", "approved", "rejected"]


class TicketDraft(BaseModel):
    equipment_id: str = Field(description="设备编号，例如 VMC-01")
    title: str = Field(description="工单标题，概括本次维修任务")
    fault_code: str | None = Field(default=None, description="报警/故障代码")
    symptoms: str = Field(default="", description="故障现象描述")
    suspected_cause: str = Field(default="", description="初步判断的可能原因")
    suggested_actions: list[str] = Field(default_factory=list, description="建议处理步骤")
    related_docs: list[str] = Field(default_factory=list, description="参考文档编号")
    priority: Priority = Field(default="medium", description="优先级")


class Ticket(BaseModel):
    id: int
    thread_id: str | None = None
    equipment_id: str
    fault_code: str | None = None
    title: str
    symptoms: str = ""
    suspected_cause: str = ""
    suggested_actions: list[str] = []
    related_docs: list[str] = []
    priority: Priority = "medium"
    status: TicketStatus = "draft"
    created_by: str = "agent"
    created_at: str = ""
    updated_at: str = ""
