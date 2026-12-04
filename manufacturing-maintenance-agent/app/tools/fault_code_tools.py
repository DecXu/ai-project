"""故障代码工具：查询指定设备的报警代码说明（基于本地模拟语料检索）。

为防止误召回导致「编造」，这里做两重约束：
1. 设备必须存在于台账，否则直接判为无信息。
2. 检索结果必须真正包含该故障代码，否则同样判为无信息。
"""

from typing import Any

from ..config import get_settings
from ..services.rag_client import RagClient
from .equipment_tools import _find_profile, _load_registry


def lookup_fault_code(
    equipment_id: str, fault_code: str, rag_client: RagClient | None = None
) -> dict[str, Any]:
    """查询某台设备某个报警代码的原因与处理，返回原始证据片段。"""
    registry = _load_registry()
    if _find_profile(registry, equipment_id) is None:
        return {
            "success": False,
            "equipment_id": equipment_id,
            "fault_code": fault_code,
            "message": f"设备台账中不存在 {equipment_id}，无法查询该报警代码，请勿臆测。",
            "results": [],
        }

    client = rag_client or RagClient(get_settings())
    query = f"{equipment_id} {fault_code} 报警 故障 原因 处理"
    results = client.search(query, top_k=5, doc_type="fault_code")

    # 只保留正文确实提到该故障代码的片段
    code = (fault_code or "").strip().lower()
    if code:
        results = [
            item for item in results if code in (item.get("content", "").lower())
        ]

    if not results:
        return {
            "success": False,
            "equipment_id": equipment_id,
            "fault_code": fault_code,
            "message": f"知识库中未检索到 {equipment_id} 的报警代码 {fault_code} 说明，请勿臆测。",
            "results": [],
        }

    return {
        "success": True,
        "equipment_id": equipment_id,
        "fault_code": fault_code,
        "count": len(results),
        "results": results,
    }
