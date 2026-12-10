"""LangChain Agent：create_agent + @tool + message history + 中间件。"""

import logging

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware
from langchain_core.messages import HumanMessage, SystemMessage

from ...config import get_settings
from ...safety.rules import apply_safety_policy, build_safety_context
from ...services.model_factory import build_chat_model
from ...services.session_service import SessionService
from ...tools.equipment_tools import get_equipment_profile
from ...tools.fault_tools import lookup_fault_code
from ...tools.knowledge_tools import search_maintenance_docs
from ...tools.ticket_tools import create_maintenance_ticket_draft
from .chains import build_summary_chain
from .prompts import SYSTEM_PROMPT

logger = logging.getLogger(__name__)

TOOLS = [
    get_equipment_profile,
    lookup_fault_code,
    search_maintenance_docs,
    create_maintenance_ticket_draft,
]


def _as_dict(content) -> dict:
    import json

    try:
        value = json.loads(content)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def build_agent(alias: str | None = None, max_steps: int | None = None):
    settings = get_settings()
    middleware = [
        ModelCallLimitMiddleware(run_limit=max_steps or settings.agent_max_steps)
    ]
    return create_agent(
        model=build_chat_model(alias=alias),
        tools=TOOLS,
        system_prompt=SYSTEM_PROMPT,
        middleware=middleware,
        name="manufacturing-maintenance-agent",
    )


def run_turn(
    question: str,
    session_id: str = "default",
    alias: str | None = None,
    max_steps: int | None = None,
) -> dict:
    """加载会话消息，运行 LangChain Agent，再持久化本轮消息。"""
    sessions = SessionService()
    history = sessions.load(session_id)
    safety_context = build_safety_context(question)
    system = SystemMessage(
        content=SYSTEM_PROMPT + (f"\n\n{safety_context}" if safety_context else "")
    )
    # 每轮使用最新安全上下文，同时保留此前 user/assistant/tool 消息。
    messages = [
        system,
        *[m for m in history if not isinstance(m, SystemMessage)],
        HumanMessage(content=question),
    ]
    agent = build_agent(alias, max_steps)
    result = agent.invoke({"messages": messages})
    all_messages = result["messages"]
    answer_message = next(
        (
            m
            for m in reversed(all_messages)
            if getattr(m, "type", "") == "ai" and m.content
        ),
        None,
    )
    answer = answer_message.content if answer_message else "未能生成回答"
    answer, safety_notes = apply_safety_policy(question, str(answer))
    if answer_message:
        answer_message.content = answer

    # 结构化摘要（LCEL 链：问题 + 最终回答 -> 结论/证据/建议行动）
    try:
        summary_chain = build_summary_chain(alias=alias)
        summary_result = summary_chain.invoke({"question": question, "answer": answer})
        summary = (
            summary_result.model_dump()
            if hasattr(summary_result, "model_dump")
            else summary_result
        )
    except Exception as exc:
        logger.warning("结构化摘要生成失败：%s", exc)
        summary = {"conclusion": answer, "evidence": [], "actions": []}

    persisted = [m for m in all_messages if not isinstance(m, SystemMessage)][-40:]
    sessions.save(session_id, persisted)

    citations = []
    for message in all_messages:
        if getattr(message, "type", "") != "tool":
            continue
        payload = _as_dict(message.content)
        for item in payload.get("results", []) if payload else []:
            if isinstance(item, dict) and item.get("doc_id"):
                citations.append(
                    {
                        key: item.get(key)
                        for key in (
                            "doc_id",
                            "page",
                            "content",
                            "score",
                            "is_simulated",
                        )
                    }
                )

    return {
        "session_id": session_id,
        "answer": answer,
        "summary": summary,
        "citations": citations,
        "steps_used": sum(1 for m in all_messages if getattr(m, "type", "") == "tool"),
        "model": get_settings().resolve_model(alias)[1],
        "thread_id": session_id,
        "safety_notes": safety_notes,
        "messages": all_messages,
    }
