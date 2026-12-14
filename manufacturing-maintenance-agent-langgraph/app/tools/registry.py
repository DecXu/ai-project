"""工具后端注册表：按 ``TOOL_BACKEND`` 开关选择原生工具或 MCP 工具。

- ``native``：使用项目内置的原生 LangChain 工具（默认，逻辑自洽、无外部依赖）。
- ``mcp``   ：通过 :mod:`app.tools.mcp_client` 调用独立 MCP 服务。

两种后端暴露的工具名称与参数 schema 完全一致，上层（agent / ToolNode / 路由）
无需感知差异。
"""

from langchain_core.tools import BaseTool

from ..config import get_settings


def get_read_tools() -> list[BaseTool]:
    """返回只读检索工具集合（设备台账 / 故障码 / 维修资料）。"""
    if get_settings().use_mcp_backend:
        from . import mcp_tools

        return mcp_tools.read_tools()
    from .equipment_tools import get_equipment_profile
    from .fault_tools import lookup_fault_code
    from .knowledge_tools import search_maintenance_docs

    return [get_equipment_profile, lookup_fault_code, search_maintenance_docs]


def get_ticket_signal_tool() -> BaseTool:
    """返回建单意图信号工具（仅登记意图，不直接建单）。"""
    if get_settings().use_mcp_backend:
        from . import mcp_tools

        return mcp_tools.ticket_signal_tool()
    from .ticket_tools import request_maintenance_ticket

    return request_maintenance_ticket
