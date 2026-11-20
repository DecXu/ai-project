from pydantic import BaseModel, Field, field_validator


class EquipmentArgs(BaseModel):
    equipment_id: str = Field(description="设备编号，例如 VMC-01")


class FaultArgs(BaseModel):
    equipment_id: str = Field(description="设备编号")
    fault_code: str = Field(description="报警代码，例如 V101")


class SearchArgs(BaseModel):
    query: str = Field(description="维修资料检索问题")
    equipment_type: str | None = None
    doc_type: str | None = None
    top_k: int = Field(default=5, ge=1, le=20)


class TicketArgs(BaseModel):
    equipment_id: str
    title: str
    fault_code: str | None = None
    symptoms: str = ""
    suspected_cause: str = ""
    suggested_actions: list[str] = []
    related_docs: list[str] = []
    priority: str = "medium"

    @field_validator("priority")
    @classmethod
    def validate_priority(cls, value: str) -> str:
        value = value.lower().strip()
        if value not in {"low", "medium", "high", "urgent"}:
            raise ValueError("priority 只能是 low / medium / high / urgent")
        return value
