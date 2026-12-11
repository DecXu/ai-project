from typing import Any

from langchain.tools import tool

from ..schemas.tools import FaultArgs
from .equipment_tools import get_equipment_profile
from .knowledge_tools import search_maintenance_docs


@tool(args_schema=FaultArgs)
def lookup_fault_code(equipment_id: str, fault_code: str) -> dict[str, Any]:
    """查询指定设备故障代码的含义和处理依据；设备或代码未验证时明确返回未找到。"""
    profile = get_equipment_profile.invoke({"equipment_id": equipment_id})
    if not profile.get("success"):
        return {
            "success": False,
            "equipment_id": equipment_id,
            "fault_code": fault_code,
            "message": profile["message"],
            "results": [],
        }
    result = search_maintenance_docs.invoke(
        {
            "query": f"{equipment_id} {fault_code} 报警 故障 原因 处理",
            "doc_type": "fault_code",
            "top_k": 5,
        }
    )
    matches = [
        item
        for item in result.get("results", [])
        if fault_code.lower() in item.get("content", "").lower()
    ]
    if not matches:
        return {
            "success": False,
            "equipment_id": equipment_id,
            "fault_code": fault_code,
            "message": f"知识库中未检索到 {equipment_id} 的 {fault_code} 说明，请勿臆测。",
            "results": [],
        }
    return {
        "success": True,
        "equipment_id": equipment_id,
        "fault_code": fault_code,
        "count": len(matches),
        "results": matches,
    }
