"""工具注册表：声明 → 校验 → 执行。

- ARG_MODELS：工具名 → Pydantic 参数模型（用于生成 JSON Schema 与参数校验）。
- TOOL_FUNCS：工具名 → 实际执行的 Python 函数。
- TOOL_SPECS：给模型看的 OpenAI tools 声明。
- execute_tool：统一执行入口，参数非法或未授权都返回结构化错误，不抛出。
"""

from pydantic import BaseModel, ValidationError

from ..schemas.tools import (
    EquipmentProfileArgs,
    FaultCodeArgs,
    SearchDocsArgs,
    TicketDraftArgs,
)
from .equipment_tools import get_equipment_profile
from .fault_code_tools import lookup_fault_code
from .knowledge_tools import search_maintenance_docs
from .ticket_tools import create_maintenance_ticket_draft

ARG_MODELS: dict[str, type[BaseModel]] = {
    "get_equipment_profile": EquipmentProfileArgs,
    "lookup_fault_code": FaultCodeArgs,
    "search_maintenance_docs": SearchDocsArgs,
    "create_maintenance_ticket_draft": TicketDraftArgs,
}

TOOL_FUNCS = {
    "get_equipment_profile": get_equipment_profile,
    "lookup_fault_code": lookup_fault_code,
    "search_maintenance_docs": search_maintenance_docs,
    "create_maintenance_ticket_draft": create_maintenance_ticket_draft,
}

TOOL_DESCRIPTIONS = {
    "get_equipment_profile": "查询设备基本信息、运行状态、常见故障码与关联文档。需要设备台账信息时调用。",
    "lookup_fault_code": "查询指定设备某个报警/故障代码的原因与处理。分析具体报警代码时优先调用。",
    "search_maintenance_docs": (
        "按关键词和设备类型检索操作手册、维修手册、SOP、故障说明等资料，"
        "返回带来源与页码的原始证据片段。需要引用资料或查找维修步骤时调用。"
    ),
    "create_maintenance_ticket_draft": "根据排查结论生成一张维修工单草稿（写入本地 SQLite）。用户要开工单或记录维修任务时调用。",
}


def build_tool_specs() -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": TOOL_DESCRIPTIONS.get(name, ""),
                "parameters": model.model_json_schema(),
            },
        }
        for name, model in ARG_MODELS.items()
    ]


TOOL_SPECS: list[dict] = build_tool_specs()


def _format_validation_error(exc: ValidationError) -> list[dict]:
    return [
        {
            "field": ".".join(str(part) for part in error["loc"]) or "(整体)",
            "message": error["msg"],
        }
        for error in exc.errors()
    ]


def execute_tool(name: str, arguments: dict) -> dict:
    """校验参数并执行工具，任何失败都转成结构化结果返回。"""
    func = TOOL_FUNCS.get(name)
    if func is None:
        return {"success": False, "error": f"未授权的工具：{name}"}

    model = ARG_MODELS.get(name)
    if model is not None:
        try:
            parsed = model.model_validate(arguments or {})
        except ValidationError as exc:
            return {
                "success": False,
                "error": "参数校验未通过，请修正后重新调用",
                "details": _format_validation_error(exc),
            }
        args = parsed.model_dump()
    else:
        args = arguments or {}

    try:
        return func(**args)
    except Exception as exc:
        return {"success": False, "error": f"工具执行失败：{type(exc).__name__}: {exc}"}
