import json
from pathlib import Path
from typing import Any

from langchain.tools import tool

from ..config import get_settings
from ..schemas.tools import EquipmentArgs


def _registry() -> dict[str, dict[str, Any]]:
    path = Path(get_settings().resolved_equipment_registry_path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


@tool(args_schema=EquipmentArgs)
def get_equipment_profile(equipment_id: str) -> dict[str, Any]:
    """查询设备台账，包括设备名称、状态、常见故障码与关联文档。"""
    data = _registry()
    profile = data.get(equipment_id)
    if profile is None:
        profile = next(
            (v for k, v in data.items() if k.upper() == equipment_id.upper()), None
        )
    if profile is None:
        return {"success": False, "message": f"未找到设备 {equipment_id} 的台账信息"}
    return {"success": True, "data": profile}
