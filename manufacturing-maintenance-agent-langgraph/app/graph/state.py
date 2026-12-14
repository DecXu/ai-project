"""图状态定义。

本项目只有**一张图**，运行期只维护一个**超集状态** ``MaintenanceState``。
意图不再"进门预分流"，而是由单 Agent 节点在运行期决定；路由分两段——
``route_after_agent``（继续收集证据 / 收尾到 verify_answer）与
``route_after_verify``（收尾后决定是否转审批）：

- 咨询分支：safety_gate → agent(ToolNode 循环) → verify_answer → END；
- 审批分支：safety_gate → agent（调用建单信号工具）→ verify_answer →（route_after_verify）
  → apply_ticket_signal → retrieve_maintenance_docs → draft → save → human_approval
  →(批准/拒绝)→ finalize。
- 安全分支：safety_gate 命中危险词 → safe_response。
- 设备号/故障码在入口 ``run_entry`` 抽取后注入，图从 START 直接进入 safety_gate。
"""

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

# ---- 意图（运行期由节点写入）----
INTENT_CONSULTATION = "consultation"
INTENT_TICKET = "ticket_request"
INTENT_DANGEROUS = "dangerous"

# ---- 路由目标节点名 ----
ROUTE_SAFE_RESPONSE = "safe_response"
ROUTE_AGENT = "agent"
ROUTE_TOOL_NODE = "tool_node"
ROUTE_VERIFY = "verify_answer"

# ---- 审批分支路由 ----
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
    # 是否允许 agent 绑定"建单意图信号"工具（统一入口为 True）
    ticket_signal_enabled: bool

    # intake 抽取
    intent: str
    equipment_id: str | None
    fault_code: str | None
    # 是否含建单意图（由 apply_ticket_signal 在命中建单信号时置位）
    ticket_requested: bool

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

