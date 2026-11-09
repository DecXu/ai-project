"""数据契约：请求体、响应体与分析结果模型。

这里的模型同时承担两个职责：
1. 生成 JSON Schema 拼进提示词，约束模型输出；
2. 校验模型返回的内容，并作为 API 的响应结构。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class EvidenceItem(BaseModel):
    """带原文依据的提取项。"""

    model_config = ConfigDict(extra="forbid")

    content: str = Field(description="提取出来的业务信息")

    evidence: str | None = Field(description="客户原文中的依据，没有则为 null")


class SalesLeadAnalysis(BaseModel):
    """销售线索分析结果，是模型必须遵守的输出契约。"""

    model_config = ConfigDict(extra="forbid")

    company_industry: str | None = Field(description="客户所属行业")

    company_background: str | None = Field(description="企业背景，仅限客户提供的信息")

    business_pains: list[EvidenceItem] = Field(description="客户提到的业务痛点")

    potential_ai_scenarios: list[EvidenceItem] = Field(
        description="潜在 AI 应用场景，不要直接认定需要 RAG 或 Agent"
    )

    deployment_requirements: list[str] = Field(
        description="部署方式、数据合规、网络隔离等技术要求，不要放预算和时间"
    )

    missing_information: list[str] = Field(description="需要向客户进一步确认的信息")

    recommended_next_steps: list[str] = Field(description="下一步销售建议")

    risk_flags: list[str] = Field(
        description="可能影响项目推进的风险，包含信息矛盾、预算未批、合规限制等"
    )


class AnalyzeRequest(BaseModel):
    """分析请求。"""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "record": "客户：我们是一家物流企业，每天有大量客服咨询，客服需要手动查询多个系统。",
                "model": "flash",
            }
        },
    )

    record: str = Field(
        min_length=10,
        max_length=20000,
        description="客户沟通记录原文，至少 10 个字符",
    )

    model: str | None = Field(
        default=None,
        description="模型别名或模型 ID，不传则使用默认模型；可用值见 GET /models",
    )


class UsageInfo(BaseModel):
    """token 用量。多次重试时为各次成功调用的累计值。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def add(self, prompt_tokens: int, completion_tokens: int, total_tokens: int) -> None:
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.total_tokens += total_tokens


class ResponseMeta(BaseModel):
    """便于调用方观测与排障的元信息。"""

    model_alias: str = Field(description="实际使用的模型别名")
    model: str = Field(description="实际调用的模型 ID")
    latency_ms: int = Field(description="本次请求总耗时（含重试）")
    usage: UsageInfo = Field(description="token 用量")
    attempts: int = Field(description="总尝试次数，1 表示首次即成功")
    request_id: str = Field(description="请求追踪 ID，与日志中的 request_id 一致")


class AnalyzeResponse(BaseModel):
    analysis: SalesLeadAnalysis
    meta: ResponseMeta


class ModelInfo(BaseModel):
    alias: str
    model: str
    is_default: bool


class ModelsResponse(BaseModel):
    models: list[ModelInfo]
    default_model: str


class HealthResponse(BaseModel):
    status: str
    version: str
    default_model: str
    models: list[str]


class ErrorResponse(BaseModel):
    error: str = Field(description="机器可读的错误码")
    message: str = Field(description="可读的错误说明")
    request_id: str | None = Field(default=None, description="请求追踪 ID")
