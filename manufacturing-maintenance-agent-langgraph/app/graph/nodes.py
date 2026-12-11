"""图节点实现（单图：咨询分支 + 审批分支共用）。

咨询分支：request_intake / safety_gate / ask_clarification / safe_response / agent / verify_answer
审批分支：retrieve_maintenance_docs / draft_maintenance_ticket / save_ticket_draft /
         human_approval / approve_ticket / reject_ticket / finalize

节点只返回"需要更新的字段"，遵循 LangGraph 的部分更新约定。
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
from ..tools.equipment_tools import get_equipment_profile
from ..tools.fault_tools import lookup_fault_code
from ..tools.knowledge_tools import search_maintenance_docs
from ..tools.ticket_tools import request_maintenance_ticket
from . import state as st

logger = logging.getLogger(__name__)

# 可被 ToolNode 真正执行的只读检索工具（不含任何写库动作）
READ_TOOLS = [
    get_equipment_profile,
    lookup_fault_code,
    search_maintenance_docs,
]

# 建单意图信号工具：agent 调用它只会触发"路由进审批分支"，不会执行建单
TICKET_SIGNAL_TOOL = request_maintenance_ticket


def agent_tools(enable_ticket_signal: bool = False) -> list:
    """返回绑定给 agent 的工具集合。

    统一入口（enable_ticket_signal=True）额外绑定建单意图信号工具，
    使 LLM 能在对话中识别"用户想建单"并把控制权交回图的审批分支。
    """
    tools = list(READ_TOOLS)
    if enable_ticket_signal:
        tools.append(TICKET_SIGNAL_TOOL)
    return tools

SYSTEM_PROMPT = """你是制造业设备维修助手，服务车间设备工程师与维修班组。
真实设备、报警、维修步骤与文档信息必须通过工具查询，不得凭记忆编造。
引用资料需包含文档编号与页码。工具没有找到依据时，明确说明未找到，不要臆测。
涉及维修时必须提醒先执行能源隔离与挂牌上锁（LOTO），禁止带电、带压作业；
维修后按 SOP-M04 试运行、验收与交接。严禁建议旁路或短接安全联锁、屏蔽报警。
当用户明确要求创建/发起维修工单时，调用 request_maintenance_ticket 登记建单意图
（该工具不会直接建单，系统会转入检索→起草→人工审批流程）。使用中文，先给结论，再给依据和必要步骤。"""

CLARIFICATION_TEMPLATE = (
    "为了准确判断，请补充以下信息：\n"
    "- 设备编号（例如 VMC-01 / AC-01 / IMM-01）；\n"
    "- 报警或故障代码（例如 V101）；\n"
    "- 具体现象（异常声音、温度、压力、停机等）。"
)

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


def classify_intent(
    question: str, equipment_id: str | None, fault_code: str | None
) -> tuple[str, bool]:
    """确定性意图分类：危险 > 工单 > 咨询 > 信息不足。"""
    info = safety.screen_question(question)
    repair_intent = info["repair_intent"]
    if info["risky_terms"]:
        return st.INTENT_DANGEROUS, repair_intent
    if safety.wants_ticket(question):
        return st.INTENT_TICKET, repair_intent
    stripped = (question or "").strip()
    if repair_intent or equipment_id or fault_code:
        return st.INTENT_CONSULTATION, repair_intent
    if len(stripped) < 6:
        return st.INTENT_UNCLEAR, repair_intent
    # 普通提问但未命中关键词，仍按咨询处理，交给模型判断
    return st.INTENT_CONSULTATION, repair_intent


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
# 共享：intake / safety_gate
# --------------------------------------------------------------------------- #
def request_intake(state: dict) -> dict:
    question = state.get("question", "")
    extracted_eq, extracted_fc = extract_equipment_and_fault(question)
    equipment_id = state.get("equipment_id") or extracted_eq
    fault_code = state.get("fault_code") or extracted_fc
    intent, repair_intent = classify_intent(question, equipment_id, fault_code)
    forced = state.get("force_intent")
    if forced in {
        st.INTENT_CONSULTATION,
        st.INTENT_TICKET,
        st.INTENT_DANGEROUS,
        st.INTENT_UNCLEAR,
    }:
        intent = forced
    ticket_requested = safety.wants_ticket(question) or forced == st.INTENT_TICKET
    wants_guidance = safety.asks_for_guidance(question)
    return {
        "intent": intent,
        "equipment_id": equipment_id,
        "fault_code": fault_code,
        "repair_intent": repair_intent,
        "ticket_requested": ticket_requested,
        "wants_guidance": wants_guidance,
    }


def safety_gate(state: dict) -> dict:
    question = state.get("question", "")
    info = safety.screen_question(question)
    flags = list(info["risky_terms"])
    blocked = bool(flags) or state.get("intent") == st.INTENT_DANGEROUS
    context = safety.build_safety_context(question)
    notes = [context] if context else []
    return {
        "safety_flags": flags,
        "safety_blocked": blocked,
        "safety_notes": notes,
    }


# --------------------------------------------------------------------------- #
# 咨询图节点
# --------------------------------------------------------------------------- #
def ask_clarification(state: dict) -> dict:
    return {
        "clarification_question": CLARIFICATION_TEMPLATE,
        "answer": CLARIFICATION_TEMPLATE,
    }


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

    answer_message = next(
        (
            m
            for m in reversed(messages)
            if getattr(m, "type", "") == "ai"
            and not getattr(m, "tool_calls", None)
            and _coerce_text(getattr(m, "content", ""))
        ),
        None,
    )
    answer = _coerce_text(answer_message.content) if answer_message else "未能生成回答"

    citations: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    for message in messages:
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

    answer, policy_notes = safety.apply_safety_policy(question, answer)
    notes = list(state.get("safety_notes") or []) + policy_notes
    verified = bool(citations) or state.get("intent") in {
        st.INTENT_UNCLEAR,
        st.INTENT_DANGEROUS,
    }
    return {
        "answer": answer,
        "citations": citations,
        "verified": verified,
        "safety_notes": notes,
    }


# --------------------------------------------------------------------------- #
# 审批图节点
# --------------------------------------------------------------------------- #
def apply_ticket_signal(state: dict) -> dict:
    """把模型在"建单意图信号"里携带的设备号/故障码并入状态。

    智能体不会执行该工具，只把参数透传到这里，供后续检索/起草使用。
    """
    messages = state.get("messages") or []
    last = messages[-1] if messages else None
    updates: dict[str, Any] = {}
    for call in getattr(last, "tool_calls", None) or []:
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
