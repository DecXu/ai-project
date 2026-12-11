"""图状态定义。

本项目只有**一张图**，由 ``route_entry`` 依据问题意图选择分支，运行期只维护一个
**超集状态** ``MaintenanceState``：

- 咨询分支：request_intake → safety_gate → agent(ToolNode 循环) → verify_answer；
- 审批分支：request_intake → safety_gate → retrieve_maintenance_docs → draft → save → human_approval →(批准/拒绝)→ finalize。
"""

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

# ---- intake 意图 ----
INTENT_CONSULTATION = "consultation"
INTENT_TICKET = "ticket_request"
INTENT_DANGEROUS = "dangerous"
INTENT_UNCLEAR = "unclear"

# ---- 咨询分支路由 ----
ROUTE_ASK_CLARIFICATION = "ask_clarification"
ROUTE_SAFE_RESPONSE = "safe_response"
ROUTE_AGENT = "agent"
ROUTE_TOOL_NODE = "tool_node"
ROUTE_VERIFY = "verify_answer"

# ---- 审批分支路由 ----
ROUTE_APPROVAL_ENTRY = "retrieve_maintenance_docs"
ROUTE_APPROVAL_SIGNAL = "apply_ticket_signal"
ROUTE_APPROVE = "approve_ticket"
ROUTE_REJECT = "reject_ticket"

# ---- 建单意图信号工具 ----
# agent 调用该工具仅表示"用户想建单"，图据此路由进审批分支，而非直接执行建单
TICKET_SIGNAL_TOOL_NAME = "request_maintenance_ticket"


class MaintenanceState(TypedDict, total=False):
    """统一状态（咨询分支 + 审批分支的超集）。"""

    # 输入
    question: str
    session_id: str
    thread_id: str
    user_id: str
    model: str | None
    max_steps: int
    # 指定意图可强制分支（例如 /api/tasks 强制走审批）
    force_intent: str
    # 是否允许 agent 绑定"建单意图信号"工具（统一入口为 True）
    ticket_signal_enabled: bool

    # intake 抽取
    intent: str
    equipment_id: str | None
    fault_code: str | None
    repair_intent: bool
    # 是否含建单意图 / 是否在征询处置建议（用于区分"纯工单"与"咨询+工单"混合意图）
    ticket_requested: bool
    wants_guidance: bool

    # 安全
    safety_flags: list[str]
    safety_blocked: bool
    safety_notes: list[str]

    # 咨询分支：Agent 循环
    messages: Annotated[list[AnyMessage], add_messages]
    steps_used: int
    citations: list[dict[str, Any]]
    answer: str
    verified: bool

    # 澄清
    clarification_question: str

    # 审批分支：检索 / 工单 / 审批
    retrieved_docs: list[dict[str, Any]]
    ticket_draft: dict[str, Any]
    ticket_id: int | None
    approval_id: int | None
    approval_payload: dict[str, Any]
    approval_decision: dict[str, Any]
    approval_status: str

    # 收尾
    final_status: str
    final_message: str

    # 路由结果（调试用）
    route: str

