"""图构建器：装配唯一的 StateGraph。

整张图同时包含"咨询分支"和"审批分支"，由条件边
（route_entry / route_after_agent / route_final / route_after_approval）
决定一次请求实际执行哪些节点。
"""

import threading
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode

from ..persistence.checkpointer import get_checkpointer
from ..tools.registry import get_read_tools
from . import nodes, routers
from . import state as st


def build_main_graph(checkpointer: BaseCheckpointSaver | None = None):
    """唯一入口图：一张图内按意图分流到"咨询"或"工单审批"。

    START -> request_intake -> safety_gate -> route_entry:
      - 危险请求 / 信息不足 : safe_response / ask_clarification -> END
      - 正常咨询            : agent(ToolNode 循环) -> verify_answer
                               -> (route_final) 若带建单意图则进审批，否则 END
      - 工单请求            : 审批分支 -> human_approval（暂停/恢复）-> finalize -> END
    所有分支最终都走到 END。
    """
    builder = StateGraph(st.MaintenanceState)

    # 公共前置
    builder.add_node("request_intake", nodes.request_intake)
    builder.add_node("safety_gate", nodes.safety_gate)

    # 咨询分支
    builder.add_node("ask_clarification", nodes.ask_clarification)
    builder.add_node("safe_response", nodes.safe_response)
    builder.add_node("agent", nodes.agent_node)
    builder.add_node("tool_node", ToolNode(get_read_tools()))
    builder.add_node("verify_answer", nodes.verify_answer)

    # 审批分支
    builder.add_node("apply_ticket_signal", nodes.apply_ticket_signal)
    builder.add_node("retrieve_maintenance_docs", nodes.retrieve_maintenance_docs)
    builder.add_node("draft_maintenance_ticket", nodes.draft_maintenance_ticket)
    builder.add_node("save_ticket_draft", nodes.save_ticket_draft)
    builder.add_node("human_approval", nodes.human_approval)
    builder.add_node("approve_ticket", nodes.approve_ticket)
    builder.add_node("reject_ticket", nodes.reject_ticket)
    builder.add_node("finalize", nodes.finalize)

    builder.add_edge(START, "request_intake")
    builder.add_edge("request_intake", "safety_gate")
    builder.add_conditional_edges(
        "safety_gate",
        routers.route_entry,
        {
            st.ROUTE_ASK_CLARIFICATION: "ask_clarification",
            st.ROUTE_SAFE_RESPONSE: "safe_response",
            st.ROUTE_AGENT: "agent",
            st.ROUTE_APPROVAL_ENTRY: "retrieve_maintenance_docs",
        },
    )

    # 咨询分支
    builder.add_conditional_edges(
        "agent",
        routers.route_after_agent,
        {
            st.ROUTE_TOOL_NODE: "tool_node",
            st.ROUTE_VERIFY: "verify_answer",
            # 模型调用建单意图信号工具 -> 先并入其参数，再转审批分支（不执行建单）
            st.ROUTE_APPROVAL_SIGNAL: "apply_ticket_signal",
        },
    )
    builder.add_edge("tool_node", "agent")
    builder.add_edge("apply_ticket_signal", "retrieve_maintenance_docs")
    builder.add_edge("ask_clarification", END)
    builder.add_edge("safe_response", END)
    # 混合意图：答疑完成后若还带建单意图，则转入审批分支（暂停）
    builder.add_conditional_edges(
        "verify_answer",
        routers.route_final,
        {
            st.ROUTE_APPROVAL_ENTRY: "retrieve_maintenance_docs",
            END: END,
        },
    )

    # 审批分支
    builder.add_edge("retrieve_maintenance_docs", "draft_maintenance_ticket")
    builder.add_edge("draft_maintenance_ticket", "save_ticket_draft")
    builder.add_edge("save_ticket_draft", "human_approval")
    builder.add_conditional_edges(
        "human_approval",
        routers.route_after_approval,
        {
            st.ROUTE_APPROVE: "approve_ticket",
            st.ROUTE_REJECT: "reject_ticket",
        },
    )
    builder.add_edge("approve_ticket", "finalize")
    builder.add_edge("reject_ticket", "finalize")
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=checkpointer or get_checkpointer())


# --------------------------------------------------------------------------- #
# 进程内缓存：复用同一张已编译图（按 checkpointer 实例失效，适配测试重置）
# --------------------------------------------------------------------------- #
_graph_lock = threading.Lock()
_cached_graph: Any = None
_cached_saver: BaseCheckpointSaver | None = None


def get_main_graph() -> Any:
    """返回进程内缓存的已编译图；checkpointer 变化（如测试重置）时自动重建。"""
    global _cached_graph, _cached_saver
    saver = get_checkpointer()
    with _graph_lock:
        if _cached_graph is None or _cached_saver is not saver:
            _cached_graph = build_main_graph(saver)
            _cached_saver = saver
        return _cached_graph
