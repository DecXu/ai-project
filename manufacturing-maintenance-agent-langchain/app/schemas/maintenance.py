from pydantic import BaseModel, Field


class AgentRequest(BaseModel):
    session_id: str = Field(default="default", min_length=1, max_length=100)
    question: str = Field(min_length=1, max_length=2000)
    model: str | None = None
    max_steps: int | None = Field(default=None, ge=1, le=20)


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
    answer: str
    summary: Summary | None = None
    citations: list[Citation] = []
    steps_used: int = 0
    model: str = ""
    thread_id: str = ""


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    session_count: int
