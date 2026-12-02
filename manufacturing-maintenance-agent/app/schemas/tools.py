"""工具参数模型：既用于运行时校验，也用于生成 OpenAI tools 的 JSON Schema。"""

from pydantic import BaseModel, Field, field_validator


class EquipmentProfileArgs(BaseModel):
    equipment_id: str = Field(min_length=1, description="设备编号，例如 VMC-01")


class FaultCodeArgs(BaseModel):
    equipment_id: str = Field(min_length=1, description="设备编号，例如 VMC-01")
    fault_code: str = Field(min_length=1, description="报警/故障代码，例如 V101")


class SearchDocsArgs(BaseModel):
    query: str = Field(
        min_length=1,
        description="检索关键词或自然语言问题，例如「VMC-01 V101 主轴过载」",
    )
    equipment_type: str | None = Field(
        default=None, description="可选，按设备类型过滤，例如 数控加工设备"
    )
    doc_type: str | None = Field(
        default=None,
        description="可选，文档类型过滤：manual(操作手册)/repair(维修手册)/fault_code(故障代码)/sop(作业规程)/faq；不传则全部",
    )
    top_k: int = Field(default=5, ge=1, le=20, description="返回证据片段数量，1~20")


class TicketDraftArgs(BaseModel):
    equipment_id: str = Field(min_length=1, description="设备编号，例如 VMC-01")
    title: str = Field(
        min_length=1, max_length=200, description="工单标题，概括本次维修任务"
    )
    fault_code: str | None = Field(default=None, description="报警/故障代码，例如 V101")
    symptoms: str = Field(default="", description="故障现象描述")
    suspected_cause: str = Field(default="", description="初步判断的可能原因")
    suggested_actions: list[str] = Field(
        default_factory=list, description="建议的处理步骤列表"
    )
    related_docs: list[str] = Field(
        default_factory=list, description="参考文档编号，例如 FC-001、MT-001"
    )
    priority: str = Field(
        default="medium", description="优先级：low / medium / high / urgent"
    )

    @field_validator("priority")
    @classmethod
    def _check_priority(cls, value: str) -> str:
        value = (value or "medium").strip().lower()
        if value not in {"low", "medium", "high", "urgent"}:
            raise ValueError("priority 只能是 low / medium / high / urgent")
        return value
