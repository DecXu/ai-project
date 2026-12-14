"""图节点实现（单图：咨询分支 + 审批分支共用）。

咨询分支：safety_gate -> agent(ToolNode 循环) -> verify_answer -> END
审批分支：safety_gate -> agent -> apply_ticket_signal ->
          retrieve_maintenance_docs -> draft_maintenance_ticket ->
          save_ticket_draft -> human_approval (暂停/恢复) ->
          approve/reject -> finalize -> END

核心变更：
- 意图不再在图外预览，也不再由确定性规则预判；Agent 节点根据 system prompt
  一次性决定：直接给出咨询建议，还是调用 request_maintenance_ticket 进入审批。
- 安全拦截（safety_gate）仍保留确定性硬闸，危险词直接拒绝，绝不交给模型。
- 设备号/故障码由入口 run_entry 抽取并注入 inputs；图从 START 直接进入 safety_gate。
"""

import json
import logging
import re
from typing import Any

from langgraph.types import interrupt

from ..approval.service import ApprovalService
from ..safety import rules as safety
from ..schemas.tools import SearchArgs
from ..services.model_factory import build_structured_model, build_tool_model
from ..services.rag_client import RagClient
from ..tickets.schemas import TicketDraft
from ..tickets.service import TicketService
from ..tools.registry import get_read_tools, get_ticket_signal_tool
from . import state as st

logger = logging.getLogger(__name__)


def agent_tools(enable_ticket_signal: bool = False) -> list:
    """返回绑定给 agent 的工具集合。

    统一入口始终绑定建单意图信号工具，使 LLM 能在对话中直接把控制权
    交回图的审批分支。
    """
    tools = list(get_read_tools())
    if enable_ticket_signal:
        tools.append(get_ticket_signal_tool())
    return tools

SYSTEM_PROMPT = """你是制造业设备维修助手，服务车间设备工程师与维修班组。

【安全红线（系统已预检，你不必重复判断，但输出必须遵守）】
- 涉及带电、带压作业、旁路安全联锁、屏蔽报警、拆解安全装置等危险操作，
  禁止给出任何操作步骤。

【业务出口——二选一，不要混在一起】
1. 用户只问“怎么修”“故障原因”等咨询：
   直接给出维修建议（故障可能原因、检查步骤、LOTO 提醒、SOP-M04 试运行要求），
   然后结束对话。
2. 用户明确要求“建单”“派工”“创建工单”等：
   调用 request_maintenance_ticket 工具登记建单意图。系统会转入
   “检索资料 → 起草工单 → 人工审批”的正式流程，由审批通过后才真正建单。
   你不需要在同一轮里给出维修建议。

【原则】
- 每个用户请求只选一个出口：要么咨询建议，要么建单。
- 若用户既要建议又要建单，可在同一条消息里先给建议文本，再调用建单工具；
  系统会在保留你的建议的同时进入审批暂停。
- 不确定时，优先当咨询处理并提示用户如需建单可明确告知。
- 使用中文，先给结论，再给依据和必要步骤，引用文档编号与页码。
- 真实设备、报警、维修步骤与文档信息必须通过工具查询，不得凭记忆编造。
"""

_EQUIPMENT_RE = re.compile(r"\b([A-Z]{2,5}-\d{2,4})\b")
_FAULT_RE = re.compile(r"\b([A-Z]\d{3})\b")


# --------------------------------------------------------------------------- #
# 公共辅助
# --------------------------------------------------------------------------- #
def extract_equipment_and_fault(question: str) -> tuple[str | None, str | None]:
    text = question or ""
    eq_match = _EQUIPMENT_RE.search(text.upper())
    fault_match = _FAULT_RE.search(text.upper())
    equipment_id = eq_match.group(1) if eq_match else None
    fault_code = fault_match.group(1) if fault_match else None
    return equipment_id, fault_code


def _coerce_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]))
        return "".join(parts)
    return str(content) if content is not None else ""


def _json_dict(content: Any) -> dict[str, Any]:
    try:
        value = json.loads(content) if isinstance(content, str) else content
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


# --------------------------------------------------------------------------- #
# 共享：safety_gate
# --------------------------------------------------------------------------- #
def safety_gate(state: dict) -> dict:
    """确定性安全硬闸：危险词直接拦截，绝不交给模型。"""
    question = state.get("question", "")
    info = safety.screen_question(question)
    flags = list(info["risky_terms"])
    blocked = bool(flags)
    intent = st.INTENT_DANGEROUS if blocked else None
    context = safety.build_safety_context(question)
    notes = [context] if context else []
    return {
        "safety_flags": flags,
        "safety_blocked": blocked,
        "safety_notes": notes,
        "intent": intent,
    }


# --------------------------------------------------------------------------- #
# 咨询图节点
# --------------------------------------------------------------------------- #
def safe_response(state: dict) -> dict:
    flags = state.get("safety_flags") or []
    message = safety.RISKY_REFUSAL
    if flags:
        message += f"\n\n检测到危险表述：{'、'.join(flags)}。"
    return {"answer": message, "safety_blocked": True}


def agent_node(state: dict) -> dict:
    messages = state.get("messages") or []
    tools = agent_tools(bool(state.get("ticket_signal_enabled")))
    model = build_tool_model(tools, alias=state.get("model"))
    response = model.invoke(messages)
    steps = (state.get("steps_used") or 0) + 1
    return {"messages": [response], "steps_used": steps}


def verify_answer(state: dict) -> dict:
    messages = state.get("messages") or []
    question = state.get("question", "")

    # 只聚焦本轮（最后一条人类消息之后）的消息：多轮历史是通过 session transcript
    # 显式拼进 messages 的，这里按"最后一条人类消息"切分，避免上一轮的答案/引用串味。
    last_human_idx = next(
        (i for i, m in reversed(list(enumerate(messages))) if getattr(m, "type", "") == "human"),
        -1,
    )
    this_turn_messages = messages[last_human_idx + 1:] if last_human_idx >= 0 else messages

    # 取本轮最后一段"有文本内容"的 AI 消息作为答案。这里不排除带 tool_calls 的消息：
    # 混合意图下模型可能在同一条消息里既写建议文本、又调用建单信号工具，建议文本要保留。
    answer_text = ""
    for message in reversed(this_turn_messages):
        if getattr(message, "type", "") == "ai":
            text = _coerce_text(getattr(message, "content", ""))
            if text:
                answer_text = text
                break

    # 本轮是否出现过建单信号（决定意图、以及是否进入混合意图）
    has_signal = any(
        call.get("name") == st.TICKET_SIGNAL_TOOL_NAME
        for message in this_turn_messages
        for call in getattr(message, "tool_calls", None) or []
    )

    # 有建议文本才应用安全兜底；纯建单（无建议）不臆造答案、也不追加 LOTO，
    # 以免被误判为"混合意图"（mode 由 answer 是否为空来区分）。
    if answer_text:
        answer, policy_notes = safety.apply_safety_policy(question, answer_text)
    else:
        answer, policy_notes = "", []

    citations: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    for message in this_turn_messages:
        if getattr(message, "type", "") != "tool":
            continue
        payload = _json_dict(message.content)
        for item in payload.get("results", []) if payload else []:
            if not isinstance(item, dict) or not item.get("doc_id"):
                continue
            key = (item.get("doc_id"), item.get("page"), (item.get("content") or "")[:40])
            if key in seen:
                continue
            seen.add(key)
            citations.append(
                {
                    key_name: item.get(key_name)
                    for key_name in ("doc_id", "page", "content", "score", "is_simulated")
                }
            )

    notes = list(state.get("safety_notes") or []) + policy_notes

    # 意图兜底：命中信号即工单（混合意图），否则咨询
    intent = state.get("intent")
    if not intent:
        intent = st.INTENT_TICKET if has_signal else st.INTENT_CONSULTATION

    verified = bool(citations)
    return {
        "answer": answer,
        "citations": citations,
        "verified": verified,
        "intent": intent,
        "safety_notes": notes,
    }


# --------------------------------------------------------------------------- #
# 审批图节点
# --------------------------------------------------------------------------- #
def apply_ticket_signal(state: dict) -> dict:
    """把模型"建单意图信号"里携带的设备号/故障码并入状态，并标记为工单意图。

    在 `verify_answer` 之后执行，此前的答案/引用/安全兜底已就绪，这里只补齐
    工单意图与参数（不再重复提取答案）。
    """
    messages = state.get("messages") or []

    last_human_idx = next(
        (i for i, m in reversed(list(enumerate(messages))) if getattr(m, "type", "") == "human"),
        -1,
    )
    turn = messages[last_human_idx + 1:] if last_human_idx >= 0 else messages

    updates: dict[str, Any] = {
        "intent": st.INTENT_TICKET,
        "ticket_requested": True,
    }

    # 合并建单信号参数（扫本轮所有消息里的信号调用）
    for message in turn:
        for call in getattr(message, "tool_calls", None) or []:
            if call.get("name") != st.TICKET_SIGNAL_TOOL_NAME:
                continue
            args = call.get("args") or {}
            if args.get("equipment_id"):
                updates["equipment_id"] = args["equipment_id"]
            if args.get("fault_code"):
                updates["fault_code"] = args["fault_code"]

    return updates


def retrieve_maintenance_docs(state: dict) -> dict:
    equipment_id = state.get("equipment_id") or ""
    fault_code = state.get("fault_code") or ""
    question = state.get("question", "")
    query = f"{equipment_id} {fault_code} 维修 故障 原因 处理 安全措施 {question}".strip()
    args = SearchArgs(query=query, top_k=5)
    docs = RagClient().search(args.query, args.top_k, args.doc_type, args.equipment_type)
    return {"retrieved_docs": docs}


def _heuristic_draft(state: dict) -> TicketDraft:
    question = state.get("question", "")
    equipment_id = state.get("equipment_id") or "UNKNOWN"
    fault_code = state.get("fault_code")
    docs = state.get("retrieved_docs") or []
    related_docs: list[str] = []
    for doc in docs:
        doc_id = doc.get("doc_id")
        if doc_id and doc_id not in related_docs:
            related_docs.append(doc_id)
    cause = ""
    for doc in docs:
        if doc.get("doc_type") == "fault_code" and doc.get("content"):
            cause = str(doc["content"])[:120]
            break
    actions = [f"参考 {d}" for d in related_docs[:5]] or [
        "按设备 SOP 执行能源隔离与挂牌上锁(LOTO)",
        "排查故障原因并记录处理过程",
        "维修后按 SOP-M04 试运行与验收",
    ]
    title = f"{equipment_id} {fault_code or ''} 维修工单".strip()
    return TicketDraft(
        equipment_id=equipment_id,
        title=title,
        fault_code=fault_code,
        symptoms=question,
        suspected_cause=cause,
        suggested_actions=actions,
        related_docs=related_docs,
        priority="high" if fault_code else "medium",
    )


def draft_maintenance_ticket(state: dict) -> dict:
    question = state.get("question", "")
    docs = state.get("retrieved_docs") or []
    evidence = "\n".join(
        f"- {d.get('doc_id')} 第{d.get('page')}页：{str(d.get('content',''))[:160]}"
        for d in docs
    )
    try:
        model = build_structured_model(TicketDraft, alias=state.get("model"))
        prompt = (
            "根据下面的故障描述与检索证据，起草一张维修工单草稿。"
            "只使用证据中的信息，不要编造；suggested_actions 要包含 LOTO 安全步骤。\n\n"
            f"设备：{state.get('equipment_id')}  故障码：{state.get('fault_code')}\n"
            f"问题：{question}\n\n证据：\n{evidence}"
        )
        draft = model.invoke(prompt)
        if not isinstance(draft, TicketDraft):
            draft = TicketDraft(**draft)
        if not draft.related_docs:
            draft.related_docs = [d.get("doc_id") for d in docs if d.get("doc_id")]
    except Exception as exc:  # noqa: BLE001
        logger.warning("结构化起草失败，改用启发式草稿：%s", exc)
        draft = _heuristic_draft(state)
    return {"ticket_draft": draft.model_dump()}


def save_ticket_draft(state: dict) -> dict:
    draft = TicketDraft(**state["ticket_draft"])
    thread_id = state.get("thread_id") or ""
    user_id = state.get("user_id") or "anonymous"
    tickets = TicketService()
    ticket = tickets.create_draft(draft, thread_id=thread_id, created_by=user_id)
    ticket = tickets.submit_for_approval(ticket["id"]) or ticket

    docs = state.get("retrieved_docs") or []
    payload = {
        "thread_id": thread_id,
        "ticket_id": ticket["id"],
        "equipment_id": ticket["equipment_id"],
        "fault_code": ticket.get("fault_code"),
        "title": ticket["title"],
        "symptoms": ticket.get("symptoms", ""),
        "suspected_cause": ticket.get("suspected_cause", ""),
        "suggested_actions": ticket.get("suggested_actions", []),
        "related_docs": ticket.get("related_docs", []),
        "priority": ticket.get("priority", "medium"),
        "evidence": [d.get("doc_id") for d in docs if d.get("doc_id")],
        "message": "请审批该维修工单草稿（批准后工单生效，拒绝则关闭草稿）。",
    }
    approval = ApprovalService().create(
        thread_id, ticket["id"], payload, requested_by=user_id
    )
    payload = {**payload, "approval_id": approval["id"]}
    return {
        "ticket_id": ticket["id"],
        "approval_id": approval["id"],
        "approval_payload": payload,
    }


def human_approval(state: dict) -> dict:
    payload = state.get("approval_payload") or {
        "thread_id": state.get("thread_id"),
        "ticket_id": state.get("ticket_id"),
        "approval_id": state.get("approval_id"),
        "message": "请审批该维修工单草稿。",
    }
    decision = interrupt(payload)
    if isinstance(decision, dict):
        normalized = decision
    else:
        normalized = {"approved": bool(decision), "reason": "", "approver": "anonymous"}
    approved = bool(normalized.get("approved"))
    return {
        "approval_decision": normalized,
        "approval_status": "approved" if approved else "rejected",
    }


def approve_ticket(state: dict) -> dict:
    ticket_id = state.get("ticket_id")
    decision = state.get("approval_decision") or {}
    if ticket_id:
        TicketService().approve(ticket_id)
        from ..security import audit

        audit.record(
            "ticket.approved",
            target=str(ticket_id),
            actor=decision.get("approver", "system"),
            detail={"thread_id": state.get("thread_id"), "reason": decision.get("reason", "")},
        )
    return {"final_status": "approved"}


def reject_ticket(state: dict) -> dict:
    ticket_id = state.get("ticket_id")
    decision = state.get("approval_decision") or {}
    if ticket_id:
        TicketService().reject(ticket_id)
        from ..security import audit

        audit.record(
            "ticket.rejected",
            target=str(ticket_id),
            actor=decision.get("approver", "system"),
            detail={"thread_id": state.get("thread_id"), "reason": decision.get("reason", "")},
        )
    return {"final_status": "rejected"}


def finalize(state: dict) -> dict:
    ticket_id = state.get("ticket_id")
    status = state.get("final_status") or "unknown"
    decision = state.get("approval_decision") or {}
    reason = decision.get("reason", "")
    if status == "approved":
        message = f"工单 #{ticket_id} 已批准，维修任务已下发，请按工单步骤执行并遵守 LOTO。"
    else:
        message = f"工单 #{ticket_id} 已被拒绝/关闭。"
        if reason:
            message += f" 审批意见：{reason}"
    return {"final_message": message}
