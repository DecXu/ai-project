"""制造业设备维修 MCP 服务。

把业务 Agent 项目里的四个工具独立成一个可被任意 MCP 客户端调用的服务：

- ``get_equipment_profile``    : 查询设备台账
- ``lookup_fault_code``        : 查询故障代码含义与处理依据
- ``search_maintenance_docs``  : 检索维修资料（RAG，返回带来源页码的原始证据）
- ``request_maintenance_ticket``: 登记"建单意图"（不会直接建单，交由审批流程处理）

用法::

    python server.py                       # 默认 stdio（供本地 MCP 客户端拉起）
    python server.py --transport http --port 8765   # 以 streamable-http 方式提供服务
"""

import argparse
import json
from pathlib import Path
from typing import Any

from fastmcp import FastMCP

from config import get_settings
from rag_client import RagClient

mcp = FastMCP(
    name="manufacturing-maintenance-mcp",
    version=get_settings().server_version,
    instructions=(
        "制造业设备维修工具集：查询设备台账、故障代码、维修资料，以及登记建单意图。"
        "所有设备、报警、维修信息必须通过工具检索获得，不得编造；"
        "维修类回答须提醒能源隔离与挂牌上锁(LOTO)并按 SOP-M04 验收。"
    ),
)


# --------------------------------------------------------------------------- #
# 领域逻辑（与业务项目原生工具保持一致，便于两端行为对齐）
# --------------------------------------------------------------------------- #
def _registry() -> dict[str, dict[str, Any]]:
    path = Path(get_settings().resolved_equipment_registry_path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _lookup_equipment(equipment_id: str) -> dict[str, Any]:
    data = _registry()
    profile = data.get(equipment_id)
    if profile is None:
        profile = next(
            (v for k, v in data.items() if k.upper() == (equipment_id or "").upper()),
            None,
        )
    if profile is None:
        return {"success": False, "message": f"未找到设备 {equipment_id} 的台账信息"}
    return {"success": True, "data": profile}


def _search_docs(
    query: str,
    equipment_type: str | None = None,
    doc_type: str | None = None,
    top_k: int = 5,
) -> dict[str, Any]:
    results = RagClient().search(query, top_k, doc_type, equipment_type)
    return {"success": bool(results), "count": len(results), "results": results}


def _lookup_fault(equipment_id: str, fault_code: str) -> dict[str, Any]:
    profile = _lookup_equipment(equipment_id)
    if not profile.get("success"):
        return {
            "success": False,
            "equipment_id": equipment_id,
            "fault_code": fault_code,
            "message": profile["message"],
            "results": [],
        }
    result = _search_docs(
        query=f"{equipment_id} {fault_code} 报警 故障 原因 处理",
        doc_type="fault_code",
        top_k=5,
    )
    matches = [
        item
        for item in result.get("results", [])
        if fault_code.lower() in (item.get("content") or "").lower()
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


# --------------------------------------------------------------------------- #
# MCP 工具
# --------------------------------------------------------------------------- #
@mcp.tool
def get_equipment_profile(equipment_id: str) -> dict[str, Any]:
    """查询设备台账，包括设备名称、状态、常见故障码与关联文档。"""
    return _lookup_equipment(equipment_id)


@mcp.tool
def lookup_fault_code(equipment_id: str, fault_code: str) -> dict[str, Any]:
    """查询指定设备故障代码的含义和处理依据；设备或代码未验证时明确返回未找到。"""
    return _lookup_fault(equipment_id, fault_code)


@mcp.tool
def search_maintenance_docs(
    query: str,
    equipment_type: str | None = None,
    doc_type: str | None = None,
    top_k: int = 5,
) -> dict[str, Any]:
    """检索维修手册、操作手册、SOP、故障代码和 FAQ，返回含来源页码的原始证据。

    doc_type 可选：manual(操作手册)/repair(维修手册)/fault_code(故障代码)/sop/faq。
    """
    return _search_docs(query, equipment_type, doc_type, top_k)


@mcp.tool
def request_maintenance_ticket(
    equipment_id: str = "", fault_code: str = "", reason: str = ""
) -> dict[str, Any]:
    """当用户明确希望为某设备/故障发起维修工单时调用。

    注意：本工具只登记"建单意图"，不会直接创建工单；系统会据此转入
    "检索资料 → 起草工单 → 人工审批"的正式流程。
    """
    return {
        "success": True,
        "intent": "ticket_request",
        "message": "已登记建单意图，转交审批流程（不会直接建单）",
        "equipment_id": equipment_id or None,
        "fault_code": fault_code or None,
        "reason": reason or None,
    }


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="制造业设备维修 MCP 服务")
    parser.add_argument(
        "--transport",
        default="stdio",
        choices=["stdio", "http", "streamable-http", "sse"],
        help="stdio（默认，本地子进程）或 http/streamable-http（网络服务）",
    )
    parser.add_argument("--host", default=settings.host)
    parser.add_argument("--port", type=int, default=settings.port)
    parser.add_argument("--no-banner", action="store_true", help="不打印启动横幅")
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp.run(transport="stdio", show_banner=not args.no_banner)
    else:
        mcp.run(
            transport=args.transport,
            host=args.host,
            port=args.port,
            show_banner=not args.no_banner,
        )


if __name__ == "__main__":
    main()
