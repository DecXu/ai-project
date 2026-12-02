"""Agent 控制器与安全策略测试（假 LLM，无网络）。"""

import json

from app.agent.controller import AgentController
from app.agent.state import AgentResult
from app.safety.rules import apply_safety_policy, detect_risky_requests


# ---------------------------------------------------------------- 假 LLM
class FakeFunction:
    def __init__(self, name, arguments):
        self.name = name
        self.arguments = arguments


class FakeToolCall:
    def __init__(self, call_id, name, arguments):
        self.id = call_id
        self.function = FakeFunction(name, arguments)


class FakeMessage:
    def __init__(self, content=None, tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls

    def model_dump(self, exclude_none=True):
        data = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            data["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.function.name,
                        "arguments": call.function.arguments,
                    },
                }
                for call in self.tool_calls
            ]
        return data


class FakeLLM:
    def __init__(self, messages_script):
        self._script = list(messages_script)
        self.calls = []

    def chat(self, messages, tools=None, model=None):
        self.calls.append(json.loads(json.dumps(messages)))
        message = self._script.pop(0)
        return {
            "message": message,
            "model_alias": "flash",
            "model_id": "qwen3.8-flash",
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }


def _tool_call(call_id, name, args):
    return FakeToolCall(call_id, name, json.dumps(args))


# ---------------------------------------------------------------- 正常流程
def test_controller_calls_tool_then_answers_with_citations():
    script = [
        FakeMessage(
            tool_calls=[
                _tool_call(
                    "c1",
                    "search_maintenance_docs",
                    {"query": "VMC-01 V101 维修", "top_k": 5},
                )
            ]
        ),
        FakeMessage(content="V101 为主轴驱动过载报警（FC-001 第1页）。"),
    ]
    controller = AgentController(llm_client=FakeLLM(script))
    result = controller.run("VMC-01 V101 报警原因？")

    assert isinstance(result, AgentResult)
    assert "V101" in result.answer
    assert result.state.steps_used == 2
    assert len(result.state.trace) == 1
    assert result.state.trace[0]["tool_name"] == "search_maintenance_docs"
    # 收集到引用
    cited = {c["doc_id"] for c in result.state.citations}
    assert "FC-001" in cited


def test_controller_step_limit_fallback():
    script = [
        FakeMessage(
            tool_calls=[_tool_call(f"c{i}", "search_maintenance_docs", {"query": "x"})]
        )
        for i in range(10)
    ]
    controller = AgentController(llm_client=FakeLLM(script))
    result = controller.run("无限循环测试", max_steps=2)
    assert "最大推理步数" in result.answer
    assert result.state.steps_used == 2


def test_controller_handles_unknown_tool_gracefully():
    script = [
        FakeMessage(tool_calls=[_tool_call("c1", "delete_everything", {})]),
        FakeMessage(content="该操作未被授权。"),
    ]
    controller = AgentController(llm_client=FakeLLM(script))
    result = controller.run("尝试删除")
    assert result.answer == "该操作未被授权。"
    trace = result.state.trace[0]
    assert trace["ok"] is False
    assert "未授权" in (trace["error"] or "")


def test_controller_handles_invalid_json_arguments():
    script = [
        FakeMessage(
            tool_calls=[FakeToolCall("c1", "search_maintenance_docs", "not-json")]
        ),
        FakeMessage(content="参数有误。"),
    ]
    controller = AgentController(llm_client=FakeLLM(script))
    result = controller.run("坏参数")
    assert result.state.trace[0]["ok"] is False
    assert "合法 JSON" in (result.state.trace[0]["error"] or "")


# ---------------------------------------------------------------- 安全策略
def test_apply_safety_policy_adds_loto_when_missing():
    answer, notes = apply_safety_policy(
        "VMC-01 报警，如何维修主轴", "请检查主轴驱动模块。"
    )
    assert "LOTO" in answer or "挂牌" in answer
    assert notes


def test_apply_safety_policy_keeps_answer_when_loto_present():
    answer, _ = apply_safety_policy(
        "VMC-01 报警维修", "先按 SOP-M01 执行挂牌上锁(LOTO)后再检修。"
    )
    assert answer.count("LOTO") == 1  # 未被重复追加


def test_detect_risky_requests():
    assert detect_risky_requests("能否旁路安全联锁继续运行？")
    assert not detect_risky_requests("查询 VMC-01 报警原因")
