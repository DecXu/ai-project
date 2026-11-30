"""pytest 配置与共享 fixture：全部不联网，使用假 LLM 客户端。"""

from __future__ import annotations

import os
import tempfile
from collections.abc import AsyncIterator

import pytest
from fastapi.testclient import TestClient

from app.config import ModelPrice, Settings
from app.llm_client import LLMClient, LLMResult
from app.main import create_app
from app.services.chat_service import ChatService
from app.services.session_service import SessionService
from app.services.tool_service import ToolService


class FakeLLMClient(LLMClient):
    """假 LLM 客户端：按预设序列返回 LLMResult，不联网。"""

    def __init__(self, settings, responses):
        # 不调用父类 __init__（会创建真实 AsyncOpenAI）
        self._settings = settings
        self.responses = list(responses)
        self.calls = []

    async def complete(
        self,
        *,
        model_alias: str,
        model: str,
        messages: list[dict[str, object]],
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
        stream: bool = False,
    ) -> LLMResult:
        self.calls.append(
            {
                "model_alias": model_alias,
                "model": model,
                "messages": messages,
                "tools": tools,
                "tool_choice": tool_choice,
                "stream": stream,
            }
        )
        if not self.responses:
            raise AssertionError("FakeLLMClient 已无预设响应")
        return self.responses.pop(0)

    async def stream_complete(
        self,
        *,
        model_alias: str,
        model: str,
        messages: list[dict[str, object]],
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
    ) -> AsyncIterator[LLMResult]:
        self.calls.append(
            {
                "model_alias": model_alias,
                "model": model,
                "messages": messages,
                "stream": True,
            }
        )
        if not self.responses:
            raise AssertionError("FakeLLMClient 已无预设响应")
        result = self.responses.pop(0)
        # 先产出文本 delta，再产出含 usage/tool_calls 的最终事件
        if result.content:
            yield LLMResult(
                content=result.content,
                model_alias=model_alias,
                model=model,
            )
        yield LLMResult(
            content="",
            model_alias=model_alias,
            model=model,
            usage=result.usage,
            latency_ms=result.latency_ms,
            tool_calls=result.tool_calls,
        )


def _make_settings() -> Settings:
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


@pytest.fixture
def settings() -> Settings:
    return _make_settings()


@pytest.fixture
def tmp_db_path():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    yield path
    os.unlink(path)


@pytest.fixture
def session_service(tmp_db_path) -> SessionService:
    return SessionService(tmp_db_path)


@pytest.fixture
def tool_service() -> ToolService:
    return ToolService(max_rounds=5)


@pytest.fixture
def app(settings, session_service, tool_service):
    app = create_app()
    app.state.settings = settings
    app.state.session_service = session_service
    app.state.tool_service = tool_service
    app.state.llm_client = FakeLLMClient(settings, [])
    app.state.chat_service = ChatService(
        settings=settings,
        session_service=session_service,
        tool_service=tool_service,
        llm_client=app.state.llm_client,
    )
    return app


@pytest.fixture
def client(app):
    return TestClient(app)
