"""手写原生 tool-calling 循环，作为 LangChain create_agent 的对照基线。"""

import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from ...config import get_settings
from ...safety.rules import apply_safety_policy, build_safety_context
from ...services.model_factory import build_chat_model
from ...services.session_service import SessionService
from ...tools.equipment_tools import get_equipment_profile
from ...tools.fault_tools import lookup_fault_code
from ...tools.knowledge_tools import search_maintenance_docs
from ...tools.ticket_tools import create_maintenance_ticket_draft
from .prompts import SYSTEM_PROMPT

TOOLS = [
    get_equipment_profile,
    lookup_fault_code,
    search_maintenance_docs,
    create_maintenance_ticket_draft,
]
_TOOL_MAP = {tool.name: tool for tool in TOOLS}


class NativeController:
    """保留自写循环，便于与 LangChain Agent graph 对照学习。"""

    def run(
        self,
        question: str,
        session_id: str = "native",
        model: str | None = None,
        max_steps: int | None = None,
    ) -> dict[str, Any]:
        settings = get_settings()
        limit = max_steps or settings.agent_max_steps
        sessions = SessionService()
        history = sessions.load(session_id)
        safety_context = build_safety_context(question)
        system = SYSTEM_PROMPT + (f"\n\n{safety_context}" if safety_context else "")
        messages = [
            SystemMessage(content=system),
            *history,
            HumanMessage(content=question),
        ]
        chat_model = build_chat_model(alias=model).bind_tools(TOOLS)
        tool_count = 0

        for _ in range(limit):
            response = chat_model.invoke(messages)
            messages.append(response)
            if not response.tool_calls:
                answer = str(response.content)
                break
            for call in response.tool_calls:
                tool = _TOOL_MAP.get(call["name"])
                if tool is None:
                    observation = {"success": False, "error": "未授权工具"}
                else:
                    try:
                        observation = tool.invoke(call["args"])
                    except Exception as exc:
                        observation = {"success": False, "error": str(exc)}
                messages.append(
                    ToolMessage(
                        content=json.dumps(
                            observation, ensure_ascii=False, default=str
                        ),
                        tool_call_id=call["id"],
                        name=call["name"],
                    )
                )
                tool_count += 1
        else:
            answer = "已达到最大推理步数，请缩小问题范围后重试。"

        answer, notes = apply_safety_policy(question, answer)
        sessions.save(
            session_id, [m for m in messages if not isinstance(m, SystemMessage)][-40:]
        )
        return {
            "session_id": session_id,
            "answer": answer,
            "steps_used": tool_count,
            "model": settings.resolve_model(model)[1],
            "thread_id": session_id,
            "safety_notes": notes,
        }
