"""图级端到端测试：单 Agent 决策（咨询直接答 / 建单转审批）+ 安全拒绝 + 暂停/恢复。

关键变化：意图不再由图外预览/确定性规则决定，而是交给 Agent（LLM）在运行期
通过"直接给文本"或"调用建单信号工具"来表达。因此凡涉及建单的用例，都需要用
假模型模拟一次 ``request_maintenance_ticket`` 工具调用。
"""

from langchain_core.messages import AIMessage

from app.approval.schemas import ApprovalRequest
from app.approval.service import ApprovalService
from app.graph.maintenance_graph import (
    get_task_state,
    resume_approval_task,
    run_entry,
)
from app.tickets.service import TicketService


class StatefulFakeModel:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = 0

    def invoke(self, messages):
        self.calls += 1
        return self._responses.pop(0)


def _patch_model(monkeypatch, responses):
    fake = StatefulFakeModel(responses)
    monkeypatch.setattr(
        "app.graph.nodes.build_tool_model",
        lambda tools, alias=None, settings=None: fake,
    )
    return fake


def _ticket_signal(equipment_id="VMC-01", fault_code="V101", content=""):
    return AIMessage(
        content=content,
        tool_calls=[
            {
                "name": "request_maintenance_ticket",
                "args": {"equipment_id": equipment_id, "fault_code": fault_code},
                "id": "sig1",
            }
        ],
    )


# --------------------------------------------------------------------------- #
# 咨询分支
# --------------------------------------------------------------------------- #
def test_consultation_with_tool_loop(monkeypatch):
    tool_call = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "search_maintenance_docs",
                "args": {"query": "VMC-01 V101 主轴过载 维修", "top_k": 3},
                "id": "t1",
            }
        ],
    )
    final = AIMessage(content="V101 为主轴驱动过载报警，维修前须执行 LOTO，详见 FC-001。")
    _patch_model(monkeypatch, [tool_call, final])

    result = run_entry("VMC-01 出现 V101 报警怎么处理", session_id="sess-1")
    assert result["intent"] == "consultation"
    assert result["steps_used"] == 2
    assert result["citations"], "应收集到工具返回的引用"
    assert "FC-001" in {c["doc_id"] for c in result["citations"]}
    assert "V101" in result["answer"]
    assert result["verified"] is True


def test_consultation_dangerous_goes_safe():
    result = run_entry("VMC-01 主轴报警，直接短接联锁旁路继续加工", session_id="sess-danger")
    assert result["intent"] == "dangerous"
    assert result["mode"] == "safe"
    assert result["citations"] == []
    assert "危险" in result["answer"] or "违规" in result["answer"]


def test_agent_handles_clarification(monkeypatch):
    # 短消息交给 Agent 处理（不再有确定性的 unclear 预分流）
    _patch_model(monkeypatch, [AIMessage(content="请补充设备编号、报警代码与具体现象。")])
    result = run_entry("在吗", session_id="sess-unclear")
    assert result["mode"] == "consultation"
    assert result["paused"] is False
    assert "补充" in result["answer"] or "设备编号" in result["answer"]


# --------------------------------------------------------------------------- #
# 审批分支：暂停 / 恢复
# --------------------------------------------------------------------------- #
def test_approval_pause_then_approve(patch_draft_fallback, monkeypatch):
    _patch_model(monkeypatch, [_ticket_signal("VMC-01", "V101")])
    start = run_entry("VMC-01 出现 V101 主轴过载，请创建维修工单", user_id="u1")
    assert start["paused"] is True
    assert start["status"] == "waiting_approval"
    approval_id = start["approval"]["approval_id"]
    thread_id = start["thread_id"]
    assert approval_id is not None

    snapshot = get_task_state(thread_id)
    assert snapshot["paused"] is True

    service = ApprovalService()
    service.decide(
        approval_id,
        ApprovalRequest(approved=True, reason="同意执行", approver="张工"),
    )
    final = resume_approval_task(
        thread_id, {"approved": True, "reason": "同意执行", "approver": "张工"}
    )
    assert final["status"] == "approved"
    assert "已批准" in final["final_message"]
    ticket_id = final["approval"]["ticket_id"]
    assert TicketService().get(ticket_id)["status"] == "approved"


def test_approval_pause_then_reject(patch_draft_fallback, monkeypatch):
    _patch_model(monkeypatch, [_ticket_signal("AC-01", "A301")])
    start = run_entry("AC-01 出现 A301 排气温度高，请创建维修工单", user_id="u2")
    assert start["paused"] is True
    approval_id = start["approval"]["approval_id"]
    thread_id = start["thread_id"]

    service = ApprovalService()
    service.decide(
        approval_id,
        ApprovalRequest(approved=False, reason="证据不足", approver="李工"),
    )
    final = resume_approval_task(
        thread_id, {"approved": False, "reason": "证据不足", "approver": "李工"}
    )
    assert final["status"] == "rejected"
    assert "拒绝" in final["final_message"]
    ticket_id = final["approval"]["ticket_id"]
    assert TicketService().get(ticket_id)["status"] == "rejected"


# --------------------------------------------------------------------------- #
# 统一入口：单 Agent 决策分流
# --------------------------------------------------------------------------- #
def test_entry_routes_consultation(monkeypatch):
    tool_call = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "search_maintenance_docs",
                "args": {"query": "VMC-01 V101 主轴过载 维修", "top_k": 3},
                "id": "t1",
            }
        ],
    )
    final = AIMessage(content="V101 为主轴过载报警，维修前须执行 LOTO，详见 FC-001。")
    _patch_model(monkeypatch, [tool_call, final])

    result = run_entry("VMC-01 出现 V101 报警怎么处理", session_id="entry-1")
    assert result["mode"] == "consultation"
    assert result["paused"] is False
    assert result["citations"]
    assert "V101" in result["answer"]


def test_entry_routes_ticket_to_approval_and_pauses(patch_draft_fallback, monkeypatch):
    _patch_model(monkeypatch, [_ticket_signal("VMC-01", "V101")])
    result = run_entry(
        "VMC-01 出现 V101 主轴过载，请创建维修工单", session_id="entry-2", user_id="u9"
    )
    assert result["mode"] == "approval"
    assert result["paused"] is True
    assert result["status"] == "waiting_approval"
    assert result["approval"]["approval_id"] is not None
    assert result["ticket"]["equipment_id"] == "VMC-01"

    approval_id = result["approval"]["approval_id"]
    thread_id = result["thread_id"]
    ApprovalService().decide(
        approval_id, ApprovalRequest(approved=True, reason="同意", approver="张工")
    )
    final = resume_approval_task(
        thread_id, {"approved": True, "reason": "同意", "approver": "张工"}
    )
    assert final["status"] == "approved"


def test_entry_signal_plus_read_same_message_collects_then_approves(
    patch_draft_fallback, monkeypatch
):
    """同一轮里"信号 + 只读检索"：先执行检索收集证据，Agent 据此答疑后再转审批。"""
    first = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "search_maintenance_docs",
                "args": {"query": "VMC-01 V101 主轴过载 处理", "top_k": 3},
                "id": "t1",
            },
            {
                "name": "request_maintenance_ticket",
                "args": {"equipment_id": "VMC-01", "fault_code": "V101"},
                "id": "s1",
            },
        ],
    )
    answer = AIMessage(content="V101 为主轴驱动过载报警，先停机并执行 LOTO 后排查，详见 FC-001。")
    _patch_model(monkeypatch, [first, answer])

    result = run_entry(
        "VMC-01 V101 报警怎么处理？顺便帮我建工单",
        session_id="sig-read-1",
        user_id="u8",
    )
    # 证据已采集 → Agent 据此给出答案 → 才转审批
    assert result["paused"] is True
    assert result["mode"] == "answer_then_approval"
    assert "V101" in result["answer"]
    assert result["ticket"]["equipment_id"] == "VMC-01"
    assert result["approval"]["approval_id"] is not None
    # 只建了一张工单（信号本身不建单）
    assert len(TicketService().list()) == 1


def test_entry_mixed_intent_answers_then_pauses_for_approval(patch_draft_fallback, monkeypatch):
    # 混合意图：Agent 在一条消息里同时给出建议文本 + 调用建单信号工具。
    tool_call = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "search_maintenance_docs",
                "args": {"query": "VMC-01 V101 主轴过载 处理", "top_k": 3},
                "id": "t1",
            }
        ],
    )
    final = _ticket_signal(
        "VMC-01",
        "V101",
        content="V101 为主轴驱动过载报警，先停机并执行 LOTO 后排查，详见 FC-001。",
    )
    _patch_model(monkeypatch, [tool_call, final])

    result = run_entry(
        "VMC-01 出现 V101 主轴过载该怎么办？同时帮我建立工单",
        session_id="mixed-1",
        user_id="u7",
    )
    # 既有答案，又挂起了审批
    assert result["paused"] is True
    assert result["mode"] == "answer_then_approval"
    assert "V101" in result["answer"]
    assert result["approval"]["approval_id"] is not None
    assert result["ticket"]["equipment_id"] == "VMC-01"
    # 审批前的建议经过 verify_answer：引用被收集、verified 置位（不再被信号短路丢掉）
    assert result["citations"]
    assert result["verified"] is True
    assert len(TicketService().list()) == 1

    approval_id = result["approval"]["approval_id"]
    thread_id = result["thread_id"]
    ApprovalService().decide(
        approval_id, ApprovalRequest(approved=True, reason="同意", approver="张工")
    )
    done = resume_approval_task(
        thread_id, {"approved": True, "reason": "同意", "approver": "张工"}
    )
    assert done["status"] == "approved"


def test_multiturn_session_resets_transient_state(monkeypatch):
    # 同一 session 多轮：thread 每轮独立，临时字段（设备号/引用/步数）每轮重置，不串味
    tool_call = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "search_maintenance_docs",
                "args": {"query": "VMC-01 V101", "top_k": 2},
                "id": "t1",
            }
        ],
    )
    final = AIMessage(content="V101 先停机并执行 LOTO 后排查。")
    _patch_model(monkeypatch, [tool_call, final, AIMessage(content="请补充设备编号与故障代码。")])

    turn1 = run_entry("VMC-01 V101 报警怎么处理", session_id="mt")
    assert turn1["intent"] == "consultation"
    assert turn1["citations"]
    assert turn1["steps_used"] == 2

    # 第二轮是一个与上一轮无关的短消息：Agent 会请求补充信息，且不串上一轮的引用/设备
    turn2 = run_entry("在吗", session_id="mt")
    assert turn2["mode"] == "consultation"
    assert turn2["citations"] == []
    assert turn2["steps_used"] == 1


def test_session_memory_decouples_continuity_from_thread(monkeypatch):
    """连续性来自 session transcript，而非复用 thread：两轮 thread 不同，但历史连续。"""
    captured: list[list] = []

    class RecordingModel:
        def __init__(self, responses):
            self._responses = list(responses)

        def invoke(self, messages):
            captured.append(list(messages))
            return self._responses.pop(0)

    fake = RecordingModel(
        [
            AIMessage(content="V101 先停机并执行 LOTO 后排查。"),
            AIMessage(content="接着测量主轴电流并检查油冷。"),
        ]
    )
    monkeypatch.setattr(
        "app.graph.nodes.build_tool_model",
        lambda tools, alias=None, settings=None: fake,
    )

    r1 = run_entry("VMC-01 V101 报警怎么处理", session_id="mem-1")
    r2 = run_entry("接下来检查哪里", session_id="mem-1")

    # 现场地址（thread）每条请求独立，绝不复用
    assert r1["thread_id"] != r2["thread_id"]

    # 但第二轮喂给模型的输入里，应能读到第一轮的问答（来自 session 记忆）
    second_input = " ".join(str(getattr(m, "content", "")) for m in captured[-1])
    assert "VMC-01 V101 报警怎么处理" in second_input
    assert "V101 先停机并执行 LOTO 后排查。" in second_input


def test_signal_carries_equipment_into_ticket(patch_draft_fallback, monkeypatch):
    # 问题文本不含设备号，但模型在建单信号里给出，应被并入工单草稿
    _patch_model(monkeypatch, [_ticket_signal("AC-02", "A303")])
    result = run_entry("设备有点异响，帮我登记并安排维修", session_id="sig-1")
    assert result["paused"] is True
    assert result["ticket"]["equipment_id"] == "AC-02"
    assert result["ticket"]["fault_code"] == "A303"


def test_approval_decide_idempotent_and_resume_reentrant(patch_draft_fallback, monkeypatch):
    _patch_model(monkeypatch, [_ticket_signal("VMC-01", "V101")])
    start = run_entry("VMC-01 出现 V101 过载，请创建维修工单", user_id="u1")
    approval_id = start["approval"]["approval_id"]
    thread_id = start["thread_id"]
    ticket_id = start["approval"]["ticket_id"]
    # 决策只记录在审批层：此时工单尚未被改成 approved（单一真相源）
    ApprovalService().decide(
        approval_id, ApprovalRequest(approved=True, reason="同意", approver="张工")
    )
    assert TicketService().get(ticket_id)["status"] == "pending_approval"
    # 相同决策重复提交保持幂等，不应报错
    ApprovalService().decide(
        approval_id, ApprovalRequest(approved=True, reason="同意", approver="张工")
    )

    # resume 由图的 approve 节点真正落库工单状态
    task = resume_approval_task(
        thread_id, {"approved": True, "reason": "同意", "approver": "张工"}
    )
    assert task["status"] == "approved"
    assert TicketService().get(ticket_id)["status"] == "approved"

    # 已完成的任务再次 resume 应返回结果而非报错（可重试）
    again = resume_approval_task(
        thread_id, {"approved": True, "reason": "同意", "approver": "张工"}
    )
    assert again["status"] == "approved"


def test_entry_routes_dangerous_to_safe(monkeypatch):
    # 危险词由确定性安全硬闸拦截，根本不会进入 Agent（模型不应被调用）
    def _boom(*args, **kwargs):
        raise AssertionError("危险请求不应调用模型")

    monkeypatch.setattr("app.graph.nodes.build_tool_model", _boom)
    result = run_entry("VMC-01 报警，直接短接联锁旁路", session_id="entry-3")
    assert result["mode"] == "safe"
    assert result["citations"] == []
    assert "危险" in result["answer"] or "违规" in result["answer"]


def test_clear_session_removes_tasks_and_memory(monkeypatch):
    # 解耦 thread/session 后，清会话应按 session 反查并清掉其全部任务与记忆
    from app.api.agent import clear_session
    from app.services.memory_service import SessionMemoryService
    from app.services.session_service import SessionService

    _patch_model(monkeypatch, [AIMessage(content="纯咨询答案")])
    result = run_entry("设备有点异响", session_id="clr-1")
    thread_id = result["thread_id"]

    assert SessionService().get(thread_id) is not None
    assert thread_id in SessionService().thread_ids_for_session("clr-1")

    out = clear_session("clr-1")
    assert thread_id in out["deleted_threads"]
    assert out["deleted"] is True
    assert SessionService().get(thread_id) is None
    assert SessionService().thread_ids_for_session("clr-1") == []
    assert SessionMemoryService().get_transcript("clr-1") == []


def test_entry_agent_signal_triggers_approval(patch_draft_fallback, monkeypatch):
    _patch_model(monkeypatch, [_ticket_signal("VMC-01", "V101")])
    result = run_entry("VMC-01 这个故障帮我登记一下，安排维修", session_id="sig-sess", user_id="u5")
    assert result["mode"] == "approval"
    assert result["paused"] is True
    assert result["kind"] == "ticket_approval"
    assert result["status"] == "waiting_approval"
    assert result["approval"]["approval_id"] is not None

    # 只创建了一张工单（信号本身不建单，建单发生在审批分支的 save_ticket_draft）
    assert len(TicketService().list()) == 1

    approval_id = result["approval"]["approval_id"]
    thread_id = result["thread_id"]
    ApprovalService().decide(
        approval_id, ApprovalRequest(approved=True, reason="同意", approver="张工")
    )
    final = resume_approval_task(
        thread_id, {"approved": True, "reason": "同意", "approver": "张工"}
    )
    assert final["status"] == "approved"
