"""维护任务编排入口。

对外提供**统一入口** ``run_entry``：不再"进门前预览意图"，而是把问题直接交给
图里的单 Agent 节点，由 LLM 在运行期决定"咨询直接答 / 建单转审批"。
另提供 ``resume_approval_task``（恢复审批）、``get_task_state``（查询现场）。

职责分离（本模块的核心约定）：
- **现场地址 = thread_id**：由 Checkpointer 管理，**每一次请求独立一条 thread**，
  只负责"保存 / 暂停 / 恢复这一次执行"，绝不跨请求复用；
- **对话连续性 = session 记忆**：由 ``SessionMemoryService`` 按 ``session_id`` 维护
  一条轻量问答 transcript，进门时显式拼进输入消息。二者彻底解耦，因此既不需要
  "预览意图选 thread"，也不存在"暂停态污染下一次请求"的问题。
"""

import logging
import uuid
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.types import Command

from ..config import get_settings
from ..safety.rules import build_safety_context
from ..services.memory_service import SessionMemoryService
from ..services.session_service import (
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


def _build_messages(session_id: str, question: str) -> list[Any]:
    """用"每轮现建 system + 按 session 搬运的历史 transcript + 本轮提问"拼接输入。

    system 提示每轮重新生成（含本轮问题的安全上下文），因此不会用到旧轮次里过期
    的安全提示；历史只回放"问/答"文本，不含工具调用，避免悬空 tool_calls。
    """
    transcript = SessionMemoryService().get_transcript(session_id)
    safety_context = build_safety_context(question)
    system = SYSTEM_PROMPT + (f"\n\n{safety_context}" if safety_context else "")

    messages: list[Any] = [SystemMessage(content=system)]
    for turn in transcript:
        if turn.get("role") == "assistant":
            messages.append(AIMessage(content=turn["content"]))
        else:
            messages.append(HumanMessage(content=turn["content"]))
    messages.append(HumanMessage(content=question))
    return messages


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
# 统一入口：一个问题 -> 单 Agent 端到端决策（咨询直接答 / 建单转审批 / 安全拒绝）
# --------------------------------------------------------------------------- #
def run_entry(
    question: str,
    session_id: str = "default",
    user_id: str = "anonymous",
    alias: str | None = None,
    max_steps: int | None = None,
    thread_id: str | None = None,
) -> dict[str, Any]:
    settings = get_settings()

    graph = get_main_graph()

    # 现场地址：每条请求一条独立 thread（与意图、与历史都无关）。
    # 调用方若要继续/恢复某一具体现场，可显式传入 thread_id。
    thread_id = thread_id or f"task-{uuid.uuid4().hex[:12]}"
    config = _config(thread_id)

    # 从当前问题抽取设备号/故障码（不沿用上一轮留下的旧值）
    eq, fc = nodes.extract_equipment_and_fault(question)

    sessions = SessionService()
    if sessions.get(thread_id) is None:
        # kind 暂按 consultation 登记，结束后再按真实结果回填
        sessions.create(
            thread_id,
            kind="consultation",
            session_id=session_id,
            question=question,
            equipment_id=eq,
            fault_code=fc,
            user_id=user_id,
        )
    sessions.update(thread_id, status=STATUS_RUNNING, question=question)

    inputs: dict[str, Any] = {
        "question": question,
        "session_id": session_id,
        "thread_id": thread_id,
        "user_id": user_id,
        "model": alias,
        "max_steps": max_steps or settings.agent_max_steps,
        # 统一入口始终绑定建单意图信号工具，让 LLM 能直接发起审批
        "ticket_signal_enabled": True,
        # 每轮重置"派生 / 临时"字段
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
        "ticket_requested": False,
        # 对话连续性：由 session transcript 显式搬运，不依赖 thread 复用
        "messages": _build_messages(session_id, question),
    }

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
        # 命中审批（由 LLM 调用建单信号工具触发），统一按审批任务登记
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
        # 生成式的混合意图答案也回填进会话记忆，便于后续多轮追问
        if state.get("answer"):
            SessionMemoryService().append_turn(session_id, question, state["answer"])
    else:
        kind = "consultation"
        block = state.get("safety_blocked") or state.get("intent") == st.INTENT_DANGEROUS
        if block:
            mode, status = "safe", STATUS_COMPLETED
        else:
            mode, status = "consultation", STATUS_COMPLETED
        sessions.update(thread_id, status=status, kind=kind)
        # 把本轮问答写入 session 记忆，形成多轮连续性
        SessionMemoryService().append_turn(session_id, question, state.get("answer", ""))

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
