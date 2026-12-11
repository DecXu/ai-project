"""设备维修领域的请求/响应模型（API 层）。"""

from pydantic import BaseModel, Field


class AgentRequest(BaseModel):
    """咨询类问答请求。"""

    session_id: str = Field(default="default", min_length=1, max_length=100)
    question: str = Field(min_length=1, max_length=2000)
    model: str | None = None
    max_steps: int | None = Field(default=None, ge=1, le=20)
    user_id: str = Field(default="anonymous", max_length=100)


class Citation(BaseModel):
    doc_id: str
    page: int | None = None
    content: str = ""
    score: float | None = None
    is_simulated: bool = False


class Summary(BaseModel):
    conclusion: str = ""
    evidence: list[str] = []
    actions: list[str] = []


class AgentResponse(BaseModel):
    session_id: str
    thread_id: str = ""
    answer: str = ""
    intent: str = ""
    mode: str = ""
    status: str = ""
    summary: Summary | None = None
    citations: list[Citation] = []
    steps_used: int = 0
    verified: bool = False
    model: str = ""
    # 统一入口：命中工单审批时返回暂停现场
    paused: bool = False
    ticket: dict | None = None
    approval: dict | None = None
    final_message: str = ""


class TaskStartRequest(BaseModel):
    """工单审批工作流请求：起草维修工单并等待人工审批。"""

    question: str = Field(min_length=1, max_length=2000)
    thread_id: str | None = Field(default=None, max_length=100)
    equipment_id: str | None = Field(default=None, max_length=50)
    fault_code: str | None = Field(default=None, max_length=50)
    model: str | None = None
    user_id: str = Field(default="anonymous", max_length=100)


class TaskResponse(BaseModel):
    thread_id: str
    status: str
    kind: str = "ticket_approval"
    question: str = ""
    ticket: dict | None = None
    approval: dict | None = None
    final_message: str = ""
    paused: bool = False


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    task_count: int
