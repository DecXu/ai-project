"""维护任务编排入口。

对外提供**统一入口** ``run_entry``：同一个问题先做意图判断，再自动分流到
咨询分支或工单审批分支。另提供 ``start_approval_task``（强制审批）、
``resume_approval_task``（恢复审批）、``get_task_state``（查询现场）等便捷函数。

所有入口都使用同一张 ``build_main_graph``（超集状态 MaintenanceState），
启动/恢复共用同一张图，保证 Checkpointer 现场一致。
"""

import logging
import uuid
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import Command

from ..config import get_settings
from ..safety.rules import build_safety_context
from ..services.session_service import (
    STATUS_CLARIFICATION,
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_REJECTED,
    STATUS_RUNNING,
    STATUS_WAITING_APPROVAL,
    SessionService,
)
from . import nodes
from . import state as st
from .builder import get_main_graph
from .nodes import SYSTEM_PROMPT

logger = logging.getLogger(__name__)


def _config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


def _model_id(alias: str | None) -> str:
    settings = get_settings()
    try:
        return settings.resolve_model(alias)[1]
    except ValueError:
        return settings.resolve_model(None)[1]


def _messages_for(config: dict, question: str, graph) -> list[Any]:
    """首轮注入系统提示，之后复用 Checkpointer 中的历史消息。"""
    prior = graph.get_state(config).values.get("messages") or []
    if prior:
        return [HumanMessage(content=question)]
    safety_context = build_safety_context(question)
    system = SYSTEM_PROMPT + (f"\n\n{safety_context}" if safety_context else "")
    return [SystemMessage(content=system), HumanMessage(content=question)]


def _preview_intent(question: str, force_intent: str | None) -> str:
    equipment_id, fault_code = nodes.extract_equipment_and_fault(question)
    intent, _ = nodes.classify_intent(question, equipment_id, fault_code)
    if force_intent:
        return force_intent
    return intent


def _unified_response(
    *,
    session_id: str,
    thread_id: str,
    kind: str,
    status: str,
    mode: str,
    state: dict,
    paused: bool,
    alias: str | None,
) -> dict[str, Any]:
    approval = None
    if state.get("approval_id"):
        approval = {
            "approval_id": state.get("approval_id"),
            "ticket_id": state.get("ticket_id"),
            "payload": state.get("approval_payload"),
        }
    return {
        "session_id": session_id,
        "thread_id": thread_id,
        "kind": kind,
        "status": status,
        "mode": mode,
        "intent": state.get("intent", ""),
        "question": state.get("question", ""),
        "answer": state.get("answer", ""),
        "citations": state.get("citations", []),
        "steps_used": state.get("steps_used", 0),
        "verified": state.get("verified", False),
        "model": _model_id(alias),
        "paused": paused,
        "ticket": state.get("ticket_draft") if paused else None,
        "approval": approval,
        "final_message": state.get("final_message", ""),
    }


# --------------------------------------------------------------------------- #
# 统一入口：一个问题 -> 自动分流（咨询 / 审批 / 安全 / 澄清）
# --------------------------------------------------------------------------- #
def run_entry(
    question: str,
    session_id: str = "default",
    user_id: str = "anonymous",
    alias: str | None = None,
    max_steps: int | None = None,
    force_intent: str | None = None,
    thread_id: str | None = None,
    equipment_id: str | None = None,
    fault_code: str | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    # 意图分类的单一来源是 nodes.classify_intent；这里只为"进图前"决定 thread/kind
    # 先做一次预览（进入图后 request_intake 会基于 state 再做一次，二者规则一致）。
    intent_preview = _preview_intent(question, force_intent)
    is_ticket = intent_preview == st.INTENT_TICKET

    # 审批（含混合意图的审批段）一律用独立 task thread：
    # 纯咨询复用 session 作为 thread（多轮累积）；而需要 interrupt 暂停的任务若落在
    # session thread 上，后续同 session 的新请求会撞上"已暂停"的现场，反而出错。
    thread_id = thread_id or (
        f"task-{uuid.uuid4().hex[:12]}" if is_ticket else session_id
    )
    kind = "ticket_approval" if is_ticket else "consultation"

    # 显式传入优先，否则从当前问题抽取（不要沿用上一轮留在状态里的旧值）
    extracted_eq, extracted_fc = nodes.extract_equipment_and_fault(question)
    eq = equipment_id or extracted_eq
    fc = fault_code or extracted_fc

    graph = get_main_graph()
    config = _config(thread_id)

    sessions = SessionService()
    if sessions.get(thread_id) is None:
        sessions.create(
            thread_id,
            kind=kind,
            question=question,
            equipment_id=eq,
            fault_code=fc,
            user_id=user_id,
        )
    sessions.update(thread_id, status=STATUS_RUNNING, question=question, kind=kind)

    inputs: dict[str, Any] = {
        "question": question,
        "session_id": session_id,
        "thread_id": thread_id,
        "user_id": user_id,
        "model": alias,
        "max_steps": max_steps or settings.agent_max_steps,
        "force_intent": force_intent,
        # 统一入口允许 agent 通过建单意图信号工具，把控制权交回审批分支
        "ticket_signal_enabled": True,
        # 每轮重置"派生 / 临时"字段：多轮复用同一 thread 时避免上一轮的值串味
        # （equipment_id/fault_code 用本轮问题重新抽取，避免旧设备号污染意图判断）
        "equipment_id": eq,
        "fault_code": fc,
        "intent": None,
        "steps_used": 0,
        "citations": [],
        "answer": "",
        "verified": False,
        "safety_flags": [],
        "safety_blocked": False,
        "safety_notes": [],
        "retrieved_docs": [],
    }
    # 始终准备对话消息：混合意图（先答疑再审批）与多轮咨询都需要 agent 参与
    inputs["messages"] = _messages_for(config, question, graph)

    try:
        graph.invoke(inputs, config)
    except Exception as exc:  # noqa: BLE001
        logger.exception("统一入口执行失败：%s", exc)
        sessions.update(thread_id, status=STATUS_FAILED)
        raise

    snapshot = graph.get_state(config)
    paused = bool(getattr(snapshot, "next", None))
    state = dict(snapshot.values) if snapshot and snapshot.values else {}

    if paused:
        # 命中审批（无论来自关键词分流还是 agent 的建单意图信号），统一按审批任务登记
        kind = "ticket_approval"
        sessions.update(
            thread_id,
            status=STATUS_WAITING_APPROVAL,
            kind=kind,
            ticket_id=state.get("ticket_id"),
            approval_id=state.get("approval_id"),
        )
        # 混合意图：已经产出了咨询答案，再挂起等审批 -> 用更明确的 mode 表达
        mode = "answer_then_approval" if state.get("answer") else "approval"
        status = STATUS_WAITING_APPROVAL
    else:
        block = state.get("safety_blocked") or state.get("intent") == st.INTENT_DANGEROUS
        if state.get("intent") == st.INTENT_UNCLEAR:
            mode, status = "clarification", STATUS_CLARIFICATION
        elif block:
            mode, status = "safe", STATUS_COMPLETED
        else:
            mode, status = "consultation", STATUS_COMPLETED
        sessions.update(thread_id, status=status)

    return _unified_response(
        session_id=session_id,
        thread_id=thread_id,
        kind=kind,
        status=status,
        mode=mode,
        state=state,
        paused=paused,
        alias=alias,
    )


# --------------------------------------------------------------------------- #
# 强制发起工单审批（不做意图判断）
# --------------------------------------------------------------------------- #
def start_approval_task(
    question: str,
    thread_id: str | None = None,
    equipment_id: str | None = None,
    fault_code: str | None = None,
    user_id: str = "anonymous",
    alias: str | None = None,
) -> dict[str, Any]:
    return run_entry(
        question=question,
        session_id=thread_id or "default",
        user_id=user_id,
        alias=alias,
        force_intent=st.INTENT_TICKET,
        thread_id=thread_id,
        equipment_id=equipment_id,
        fault_code=fault_code,
    )


# --------------------------------------------------------------------------- #
# 恢复被暂停的审批任务（与启动共用 build_main_graph）
# --------------------------------------------------------------------------- #
def resume_approval_task(thread_id: str, decision: dict[str, Any]) -> dict[str, Any]:
    graph = get_main_graph()
    config = _config(thread_id)
    snapshot = graph.get_state(config)
    state = dict(snapshot.values) if snapshot and snapshot.values else {}

    if not getattr(snapshot, "next", None):
        # 已经恢复过（例如上次响应丢失后重试）：直接返回已完成的结果，避免误报冲突
        if state.get("final_status"):
            approved = state.get("final_status") == "approved"
            return _unified_response(
                session_id=state.get("session_id", thread_id),
                thread_id=thread_id,
                kind="ticket_approval",
                status="approved" if approved else "rejected",
                mode="approval",
                state=state,
                paused=False,
                alias=None,
            )
        raise ValueError(f"任务 {thread_id} 当前没有可恢复的中断")

    graph.invoke(Command(resume=decision), config)
    state = dict(graph.get_state(config).values)

    approved = bool(decision.get("approved"))
    status = "approved" if approved else "rejected"
    sessions = SessionService()
    sessions.update(
        thread_id,
        status=STATUS_COMPLETED if approved else STATUS_REJECTED,
        ticket_id=state.get("ticket_id"),
        approval_id=state.get("approval_id"),
    )
    return _unified_response(
        session_id=state.get("session_id", thread_id),
        thread_id=thread_id,
        kind="ticket_approval",
        status=status,
        mode="approval",
        state=state,
        paused=False,
        alias=None,
    )


def get_task_state(thread_id: str, kind: str = "ticket_approval") -> dict[str, Any]:
    graph = get_main_graph()
    snapshot = graph.get_state(_config(thread_id))
    state = dict(snapshot.values) if snapshot and snapshot.values else {}
    paused = bool(getattr(snapshot, "next", None))
    return {
        "thread_id": thread_id,
        "kind": kind,
        "paused": paused,
        "state": state,
    }
