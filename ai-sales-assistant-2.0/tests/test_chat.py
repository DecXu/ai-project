"""聊天服务测试：不联网，使用假 LLM 客户端。"""

from __future__ import annotations

import asyncio

from app.config import ModelPrice, Settings
from app.llm_client import LLMResult, UsageInfo
from app.services.chat_service import ChatService


def run(coro):
    return asyncio.run(coro)


class FakeLLMClient:
    def __init__(self, settings, responses):
        self._settings = settings
        self.responses = list(responses)
        self.calls = []

    async def complete(
        self,
        *,
        model_alias: str,
        model: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
        stream: bool = False,
    ) -> LLMResult:
        self.calls.append({"model_alias": model_alias, "model": model})
        if not self.responses:
            raise AssertionError("no responses left")
        return self.responses.pop(0)

    async def stream_complete(
        self,
        *,
        model_alias: str,
        model: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
    ):
        if not self.responses:
            raise AssertionError("no responses left")
        result = self.responses.pop(0)
        if result.content:
            yield LLMResult(
                content=result.content, model_alias=model_alias, model=model
            )
        yield LLMResult(
            content="",
            model_alias=model_alias,
            model=model,
            usage=result.usage,
            tool_calls=result.tool_calls,
        )


def _settings() -> Settings:
    return Settings(
        api_key="test-key",
        base_url="https://test.example/v1",
        models={"flash": "qwen3.8-flash", "strong": "qwen-max"},
        default_model="flash",
        prices={
            "qwen3.8-flash": ModelPrice(
                model="qwen3.8-flash",
                alias="flash",
                input_per_1m=0.15,
                output_per_1m=0.6,
                currency="CNY",
                source="https://example.com/prices",
                fetched_at="2026-11-30",
            ),
            "qwen-max": ModelPrice(
                model="qwen-max",
                alias="strong",
                input_per_1m=2.4,
                output_per_1m=9.6,
                currency="CNY",
                source="https://example.com/prices",
                fetched_at="2026-11-30",
            ),
        },
        max_tool_rounds=5,
        session_max_turns=10,
    )


def _text_result(content: str, model="qwen3.8-flash", alias="flash") -> LLMResult:
    return LLMResult(
        content=content,
        model_alias=alias,
        model=model,
        usage=UsageInfo(prompt_tokens=10, completion_tokens=5, total_tokens=15),
    )


def _tool_call_result(tool_calls, model="qwen3.8-flash", alias="flash") -> LLMResult:
    return LLMResult(
        content="",
        model_alias=alias,
        model=model,
        tool_calls=tool_calls,
        usage=UsageInfo(prompt_tokens=20, completion_tokens=8, total_tokens=28),
    )


def test_chat_plain_text(session_service, tool_service):
    settings = _settings()
    llm = FakeLLMClient(settings, [_text_result("你好！我是 AI 销售助手。")])
    chat = ChatService(settings, session_service, tool_service, llm)

    sid = session_service.create_session()["session_id"]
    resp = run(chat.chat(sid, "你好", None))

    assert resp.content == "你好！我是 AI 销售助手。"
    assert resp.rounds == 1
    assert resp.usage.total_tokens == 15
    assert resp.cost is not None
    assert resp.cost.total_cost > 0


def test_chat_tool_then_final(session_service, tool_service):
    settings = _settings()
    first = _tool_call_result(
        [
            {
                "id": "tc_1",
                "name": "calculate_savings",
                "arguments": '{"employees": 50, "hours_per_week": 20, "hourly_cost": 45, "reduction_rate": 0.6}',
            }
        ]
    )
    second = _text_result("一年可节省 140,400 元。")
    llm = FakeLLMClient(settings, [first, second])
    chat = ChatService(settings, session_service, tool_service, llm)

    sid = session_service.create_session()["session_id"]
    resp = run(chat.chat(sid, "50 个客服，替代 60% 工作量，一年省多少？", None))

    assert resp.rounds == 2
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].tool == "calculate_savings"
    assert resp.tool_calls[0].result["annual_savings"] == 1404000.0
    assert "140,400" in resp.content


def test_max_tool_rounds_terminates(session_service, tool_service):
    settings = _settings()
    # frozen dataclass，重新构造带 max_tool_rounds=2 的 settings
    import dataclasses

    settings = dataclasses.replace(settings, max_tool_rounds=2)
    tool_call = _tool_call_result(
        [
            {
                "id": "tc_x",
                "name": "search_solution_catalog",
                "arguments": '{"industry": "物流", "scenario": "客户咨询自动化"}',
            }
        ]
    )
    llm = FakeLLMClient(settings, [tool_call, tool_call])
    chat = ChatService(settings, session_service, tool_service, llm)

    sid = session_service.create_session()["session_id"]
    resp = run(chat.chat(sid, "查方案", None))

    assert resp.rounds == 2
    assert "最大工具调用轮数" in resp.content
