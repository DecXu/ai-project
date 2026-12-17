"""MCP 后端工具：把远程 MCP 服务上的四个工具包装成本地 LangChain 工具。

工具名称、参数 schema 与原生工具完全一致，因此图的路由、``ToolNode`` 执行与
引用收集逻辑都无需感知后端差异——是否走 MCP 仅由 ``TOOL_BACKEND`` 开关决定。
"""

from typing import Any

from langchain.tools import tool

from ..schemas.tools import EquipmentArgs, FaultArgs, SearchArgs
from .mcp_client import get_mcp_client, normalize_tool_result


@tool("get_equipment_profile", args_schema=EquipmentArgs)
def get_equipment_profile(equipment_id: str) -> dict[str, Any]:
    """查询设备台账，包括设备名称、状态、常见故障码与关联文档。"""
    return normalize_tool_result(
        get_mcp_client().call_tool(
            "get_equipment_profile", {"equipment_id": equipment_id}
        )
    )


@tool("lookup_fault_code", args_schema=FaultArgs)
def lookup_fault_code(equipment_id: str, fault_code: str) -> dict[str, Any]:
    """查询指定设备故障代码的含义和处理依据；设备或代码未验证时明确返回未找到。"""
    return normalize_tool_result(
        get_mcp_client().call_tool(
            "lookup_fault_code",
            {"equipment_id": equipment_id, "fault_code": fault_code},
        )
    )


@tool("search_maintenance_docs", args_schema=SearchArgs)
def search_maintenance_docs(
    query: str,
    equipment_type: str | None = None,
    doc_type: str | None = None,
    top_k: int = 5,
) -> dict[str, Any]:
    """检索维修手册、操作手册、SOP、故障代码和 FAQ，返回含来源页码的原始证据。"""
    return normalize_tool_result(
        get_mcp_client().call_tool(
            "search_maintenance_docs",
            {
                "query": query,
                "equipment_type": equipment_type,
                "doc_type": doc_type,
                "top_k": top_k,
            },
        )
    )


@tool("request_maintenance_ticket")
def request_maintenance_ticket(
    equipment_id: str = "", fault_code: str = "", reason: str = ""
) -> dict[str, Any]:
    """当用户明确希望为某设备/故障发起维修工单时调用。

    注意：本工具只登记"建单意图"，**不会直接创建工单**。系统会据此把会话转入
    "检索资料 → 起草工单 → 人工审批"的正式流程，由审批通过后才真正建单。
    """
    return normalize_tool_result(
        get_mcp_client().call_tool(
            "request_maintenance_ticket",
            {"equipment_id": equipment_id, "fault_code": fault_code, "reason": reason},
        )
    )


def read_tools() -> list:
    """MCP 后端的只读检索工具集合（与 registry.get_read_tools 的原生实现对应）。"""
    return [get_equipment_profile, lookup_fault_code, search_maintenance_docs]


def ticket_signal_tool():
    """MCP 后端的建单意图信号工具（与 registry.get_ticket_signal_tool 的原生实现对应）。"""
    return request_maintenance_ticket
