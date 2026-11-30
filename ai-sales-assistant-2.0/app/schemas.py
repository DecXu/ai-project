"""Pydantic 数据契约：会话、聊天请求/响应、工具调用、Token 成本。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class SessionCreateResponse(BaseModel):
    session_id: str = Field(description="新建会话的唯一标识")
    created_at: str = Field(description="创建时间（ISO 8601）")


class Message(BaseModel):
    id: int | None = Field(default=None, description="消息ID，历史读取时返回")
    role: str = Field(description="user / assistant / tool / system")
    content: str = Field(description="消息正文")
    created_at: str | None = Field(default=None, description="创建时间")


class MessageListResponse(BaseModel):
    session_id: str
    count: int
    messages: list[Message]


class SessionDeleteResponse(BaseModel):
    session_id: str
    deleted: bool


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(description="会话ID")
    message: str = Field(min_length=1, description="用户输入")
    model: str | None = Field(
        default=None, description="模型别名或模型ID，不传则使用默认模型"
    )


class ToolCallResult(BaseModel):
    tool: str = Field(description="工具名称")
    arguments: str = Field(description="原始参数字符串")
    result: object = Field(description="工具执行结果或错误信息")


class UsageInfo(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class CostInfo(BaseModel):
    model: str = Field(description="模型ID")
    currency: str = Field(description="货币单位")
    input_cost: float = Field(description="输入令价")
    output_cost: float = Field(description="输出令价")
    total_cost: float = Field(description="总成本")


class ChatResponse(BaseModel):
    session_id: str
    content: str = Field(description="助手最终回答文本")
    tool_calls: list[ToolCallResult] = Field(
        default_factory=list, description="本次对话发生的工具调用"
    )
    rounds: int = Field(description="实际进行的模型调用轮数")
    usage: UsageInfo = Field(description="Token 用量（含重试累计）")
    cost: CostInfo | None = Field(
        default=None, description="Token 成本估算，无价格配置时为 null"
    )
    model_alias: str
    model: str


class ChatStreamEvent(BaseModel):
    type: str = Field(description="delta / tool_call / final / error")
    data: object


class HealthResponse(BaseModel):
    status: str
    version: str
    default_model: str
    models: list[str]


class ErrorResponse(BaseModel):
    error: str = Field(description="机器可读的错误码")
    message: str = Field(description="可读的错误说明")
    request_id: str | None = Field(default=None, description="请求追踪 ID")
