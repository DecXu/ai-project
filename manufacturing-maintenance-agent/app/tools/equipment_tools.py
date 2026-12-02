"""设备台账工具：查询设备基本信息与关联文档。"""

import json
from pathlib import Path
from typing import Any

from ..config import get_settings


def _load_registry() -> dict[str, dict[str, Any]]:
    path = Path(get_settings().resolved_equipment_registry_path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _find_profile(
    registry: dict[str, dict[str, Any]], equipment_id: str
) -> dict[str, Any] | None:
    if equipment_id in registry:
        return registry[equipment_id]
    target = (equipment_id or "").strip().upper()
    for key, profile in registry.items():
        if key.upper() == target:
            return profile
    return None


def get_equipment_profile(equipment_id: str) -> dict[str, Any]:
    """按设备编号查询基本信息、状态、常见故障码与关联文档。"""
    registry = _load_registry()
    profile = _find_profile(registry, equipment_id)
    if profile is None:
        return {
            "success": False,
            "message": f"未找到设备 {equipment_id} 的台账信息",
        }
    return {
        "success": True,
        "data": profile,
    }
