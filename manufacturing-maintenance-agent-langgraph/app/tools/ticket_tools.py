"""建单相关工具。

仅保留"建单意图信号"工具：对话 agent 调用它只登记意图、不落库，
真正建单由审批分支的 save_ticket_draft 节点完成（避免绕过审批的副作用）。
"""

from typing import Any

from langchain.tools import tool


@tool
def request_maintenance_ticket(
    equipment_id: str = "", fault_code: str = "", reason: str = ""
) -> dict[str, Any]:
    """当用户明确希望为某设备/故障发起维修工单时调用。

    注意：本工具只登记"建单意图"，**不会直接创建工单**。系统会据此把会话转入
    "检索资料 → 起草工单 → 人工审批"的正式流程，由审批通过后才真正建单。
    """
    return {
        "success": True,
        "intent": "ticket_request",
        "message": "已登记建单意图，转交审批流程（不会直接建单）",
        "equipment_id": equipment_id or None,
        "fault_code": fault_code or None,
        "reason": reason or None,
    }
