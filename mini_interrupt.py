from typing_extensions import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class State(TypedDict):
    task: str
    approval: dict | None
    result: str


def create_draft(state: State):
    return {
        "result": f"已生成任务草稿：{state['task']}"
    }


def wait_for_approval(state: State):
    # 暂停并把审批信息暴露给外部；恢复时返回 Command(resume=...) 的内容
    decision = interrupt({
        "task": state["task"],
        "draft": state["result"],
        "message": "请审批此任务（输入 y/yes 批准，其他任意内容拒绝）",
    })
    return {
        "approval": decision
    }


def finalize(state: State):
    approval = state.get("approval") or {}
    approved = bool(approval.get("approved"))
    reason = approval.get("reason", "").strip()

    if approved:
        result = f"任务已批准（备注：{reason or '无'}）"
    else:
        result = f"任务已拒绝（原因：{reason or '未批准'}）"

    return {
        "result": result
    }


def collect_human_decision(interrupt_payload: dict) -> dict:
    print("\n" + "=" * 40)
    print("【收到审批中断请求】")
    print(f"任务内容：{interrupt_payload.get('task')}")
    print(f"草稿结果：{interrupt_payload.get('draft')}")
    print(f"提示说明：{interrupt_payload.get('message')}")
    print("=" * 40)

    raw_choice = input("是否批准？[y/n]: ").strip().lower()
    approved = raw_choice in {"y", "yes", "true", "1", "是"}
    reason = input("补充说明/审批意见（可直接回车跳过）: ").strip()

    return {
        "approved": approved,
        "reason": reason,
    }


def run_interactive_approval(task_name: str, thread_id: str = "cli-approval-001") -> dict:
    builder = StateGraph(State)
    builder.add_node("create_draft", create_draft)
    builder.add_node("wait_for_approval", wait_for_approval)
    builder.add_node("finalize", finalize)

    builder.add_edge(START, "create_draft")
    builder.add_edge("create_draft", "wait_for_approval")
    builder.add_edge("wait_for_approval", "finalize")
    builder.add_edge("finalize", END)

    checkpointer = InMemorySaver()
    graph = builder.compile(checkpointer=checkpointer)
    config = {"configurable": {"thread_id": thread_id}}

    # 1. 首次运行：执行到 interrupt() 时暂停
    current_state = graph.invoke({"task": task_name}, config=config)

    # 2. 如果存在未处理的中断，循环读取终端输入并恢复
    while "__interrupt__" in current_state and current_state["__interrupt__"]:
        latest_interrupt = current_state["__interrupt__"][0]
        payload = latest_interrupt.value if isinstance(latest_interrupt.value, dict) else {"message": latest_interrupt.value}
        human_decision = collect_human_decision(payload)
        current_state = graph.invoke(Command(resume=human_decision), config=config)

    return current_state


if __name__ == "__main__":
    task_input = input("请输入要审批的任务名称（直接回车使用默认任务）: ").strip()
    task_name = task_input or "重启生产数据库只读副本"

    final_state = run_interactive_approval(task_name)
    print("\n【流程结束，最终状态】:")
    print(final_state)