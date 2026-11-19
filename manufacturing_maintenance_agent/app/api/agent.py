"""Agent HTTP 接口（三个业务接口）：

- POST /api/agent/run    提交问题并运行 Agent
- GET  /api/agent/tools  查看已注册的工具清单
- GET  /api/tickets      查看已生成的维修工单草稿
"""

import logging

from fastapi import APIRouter, HTTPException

from ..agent.controller import AgentController
from ..schemas.agent import (
    AgentRunRequest,
    AgentRunResponse,
    TicketListResponse,
    TicketRecord,
    ToolInfo,
    ToolListResponse,
)
from ..storage.database import get_ticket_store
from ..tools.registry import TOOL_SPECS

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["agent"])


@router.post("/agent/run", response_model=AgentRunResponse)
def run_agent_endpoint(payload: AgentRunRequest) -> dict:
    controller = AgentController()
    try:
        result = controller.run(
            payload.question, model=payload.model, max_steps=payload.max_steps
        )
    except Exception as exc:  # 模型/工具异常统一转 502，避免泄露堆栈
        logger.exception("Agent 运行失败")
        raise HTTPException(status_code=502, detail=f"Agent 运行失败：{exc}") from exc
    return result.to_response_dict()


@router.get("/agent/tools", response_model=ToolListResponse)
def list_tools_endpoint() -> dict:
    tools = []
    for spec in TOOL_SPECS:
        function = spec["function"]
        tools.append(
            ToolInfo(
                name=function["name"],
                description=function["description"],
                parameters=function["parameters"],
            )
        )
    return {"tools": tools, "count": len(tools)}


@router.get("/tickets", response_model=TicketListResponse)
def list_tickets_endpoint(limit: int = 50) -> dict:
    limit = max(1, min(limit, 200))
    store = get_ticket_store()
    tickets = [TicketRecord(**ticket) for ticket in store.list(limit)]
    return {"tickets": tickets, "count": len(tickets)}
