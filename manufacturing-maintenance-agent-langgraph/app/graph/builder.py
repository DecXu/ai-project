"""图构建器：装配唯一的 StateGraph。

**单图、单 Agent 决策**：不再"进门按意图预分流"。整张图的业务分流只有一个点——
``route_after_agent``，由 LLM 是否调用建单信号工具决定走咨询还是审批。

  START -> safety_gate(确定性安全硬闸；设备号/故障码已在 inputs 中):
    - 危险/被拦截 : safe_response -> END
    - 其余        : agent(ToolNode 循环)
                     -> (route_after_agent):
                         - 调用建单信号工具 -> apply_ticket_signal -> 审批分支
                         - 另有工具调用     -> tool_node -> agent
                         - 无工具调用       -> verify_answer -> END
  审批分支：apply_ticket_signal -> retrieve_maintenance_docs -> draft_maintenance_ticket
            -> save_ticket_draft -> human_approval（暂停/恢复）-> approve/reject
            -> finalize -> END
"""

import threading
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode

from ..persistence.checkpointer import get_checkpointer
from ..tools.registry import get_read_tools, get_ticket_signal_tool
from . import nodes, routers
from . import state as st


def build_main_graph(checkpointer: BaseCheckpointSaver | None = None):
    """唯一入口图：单 Agent 节点端到端决定"咨询直接答 / 建单转审批"。"""
    builder = StateGraph(st.MaintenanceState)

    # 公共前置：安全硬闸（设备号/故障码已由 run_entry 抽取注入 inputs）
    builder.add_node("safety_gate", nodes.safety_gate)

    # 咨询分支
    builder.add_node("safe_response", nodes.safe_response)
    builder.add_node("agent", nodes.agent_node)
    builder.add_node("tool_node", ToolNode(get_read_tools() + [get_ticket_signal_tool()]))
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

    # 前置：安全硬闸 -> 安全分流
    builder.add_edge(START, "safety_gate")
    builder.add_conditional_edges(
        "safety_gate",
        routers.route_after_safety,
        {
            st.ROUTE_SAFE_RESPONSE: "safe_response",
            st.ROUTE_AGENT: "agent",
        },
    )
    builder.add_edge("safe_response", END)

    # 单 Agent 决策：先保证证据收集，再统一到 verify_answer 收尾
    builder.add_conditional_edges(
        "agent",
        routers.route_after_agent,
        {
            st.ROUTE_TOOL_NODE: "tool_node",
            st.ROUTE_VERIFY: "verify_answer",
        },
    )
    builder.add_edge("tool_node", "agent")
    # verify 之后：本轮出现过建单信号 -> 转审批（先答疑再审批）；否则结束
    builder.add_conditional_edges(
        "verify_answer",
        routers.route_after_verify,
        {
            st.ROUTE_APPROVAL_SIGNAL: "apply_ticket_signal",
            END: END,
        },
    )

    # 审批分支：检索 -> 起草 -> 保存 -> 人工审批 -> 收尾
    builder.add_edge("apply_ticket_signal", "retrieve_maintenance_docs")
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
