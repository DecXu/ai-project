"""工具后端接口：展示当前生效的工具后端，并（在 MCP 模式下）自检 MCP 连通性。"""

from typing import Any

from fastapi import APIRouter

from ..config import get_settings
from ..tools.registry import get_read_tools, get_ticket_signal_tool

router = APIRouter(prefix="/api", tags=["tools"])


@router.get("/tools")
def list_tools() -> dict[str, Any]:
    """返回当前工具后端、已绑定工具名，以及 MCP 服务的连通性自检结果。"""
    settings = get_settings()
    read_tools = get_read_tools()
    ticket_tool = get_ticket_signal_tool()

    result: dict[str, Any] = {
        "backend": settings.tool_backend,
        "read_tools": [getattr(tool, "name", repr(tool)) for tool in read_tools],
        "ticket_tool": getattr(ticket_tool, "name", repr(ticket_tool)),
    }

    if settings.use_mcp_backend:
        from ..tools.mcp_client import get_mcp_client

        result["mcp"] = {
            "transport": settings.mcp_transport,
            "server_url": settings.mcp_server_url
            if settings.mcp_transport == "http"
            else str(settings.resolved_mcp_server_path),
        }
        try:
            result["mcp"]["connected"] = True
            result["mcp"]["server_tools"] = get_mcp_client().list_tool_names()
        except Exception as exc:  # noqa: BLE001
            result["mcp"]["connected"] = False
            result["mcp"]["error"] = str(exc)

    return result
