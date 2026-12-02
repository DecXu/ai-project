"""Agent 接口的请求 / 响应模型。"""

from pydantic import BaseModel, Field


class Evidence(BaseModel):
    """一条检索证据片段。"""

    doc_id: str
    page: int | None = None
    equipment_id: str | None = None
    doc_type: str | None = None
    section: str | None = None
    content: str
    score: float | None = None
    is_simulated: bool = False


class ToolCallTrace(BaseModel):
    """一次工具调用的记录，便于追溯 Agent 的决策过程。"""

    step: int
    tool_name: str
    arguments: dict
    ok: bool
    observation: dict | None = None
    error: str | None = None


class AgentRunRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000, description="用户问题")
    model: str | None = Field(
        default=None, description="模型别名，默认取 LLM_DEFAULT_MODEL"
    )
    max_steps: int | None = Field(
        default=None, ge=1, le=20, description="Agent 最大步数"
    )
    use_rag: bool = Field(default=True, description="是否允许调用 RAG 检索类工具")


class AgentRunResponse(BaseModel):
    answer: str
    citations: list[Evidence] = Field(default_factory=list)
    trace: list[ToolCallTrace] = Field(default_factory=list)
    steps_used: int
    model_alias: str
    model: str
    safety_notes: list[str] = Field(default_factory=list)
    latency_ms: int
    usage: dict = Field(default_factory=dict)


class ToolInfo(BaseModel):
    name: str
    description: str
    parameters: dict


class ToolListResponse(BaseModel):
    tools: list[ToolInfo]
    count: int


class TicketRecord(BaseModel):
    id: int
    equipment_id: str
    fault_code: str | None = None
    title: str
    symptoms: str = ""
    suspected_cause: str = ""
    suggested_actions: list[str] = Field(default_factory=list)
    related_docs: list[str] = Field(default_factory=list)
    priority: str = "medium"
    status: str = "draft"
    created_at: str = ""


class TicketListResponse(BaseModel):
    tickets: list[TicketRecord]
    count: int


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    rag_mode: str
    tool_count: int
    ticket_count: int
