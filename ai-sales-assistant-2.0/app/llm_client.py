"""LLM 调用封装：OpenAI 兼容客户端、工具调用、流式输出、Token 用量与重试。

设计要点：
- 单次调用由 tenacity 负责有限次重试，不与 service 层重复重试；
- SDK 自带重试关闭（max_retries=0），避免两层重试叠加；
- 支持函数工具调用（tools）与文本流式输出（stream=True）；
- 日志只记录模型别名、模型 ID、耗时、用量，绝不记录 api_key 与客户原文全文；
- 所有异常收敛成 LLMError，带 code / status_code / retryable，供上层映射成 HTTP 状态码。
"""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    RateLimitError,
)
from tenacity import (
    AsyncRetrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from .config import Settings
from .schemas import UsageInfo

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """调用上游模型失败。code 供程序判断，status_code 用于 HTTP 响应。"""

    def __init__(
        self,
        message: str,
        *,
        code: str,
        status_code: int,
        retryable: bool,
    ):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.retryable = retryable


@dataclass
class LLMResult:
    content: str
    model_alias: str
    model: str
    usage: UsageInfo = field(default_factory=UsageInfo)
    latency_ms: int = 0
    tool_calls: list[dict] = field(default_factory=list)


def _is_retryable_llm_error(exc: BaseException) -> bool:
    return isinstance(exc, LLMError) and exc.retryable


def _map_exception(exc: Exception) -> LLMError:
    """把 SDK 异常翻译成带语义的 LLMError。

    注意顺序：具体异常在前，APIStatusError 兜底在后。
    """
    if isinstance(exc, APITimeoutError):
        return LLMError(
            "调用模型超时", code="upstream_timeout", status_code=504, retryable=True
        )
    if isinstance(exc, RateLimitError):
        return LLMError(
            "上游限流，请稍后重试",
            code="upstream_rate_limited",
            status_code=429,
            retryable=True,
        )
    if isinstance(exc, AuthenticationError):
        # 不回传上游原文，避免泄漏密钥相关细节
        return LLMError(
            "模型服务鉴权失败",
            code="upstream_auth_failed",
            status_code=502,
            retryable=False,
        )
    if isinstance(exc, BadRequestError):
        return LLMError(
            "请求参数被模型服务拒绝",
            code="upstream_bad_request",
            status_code=400,
            retryable=False,
        )
    if isinstance(exc, InternalServerError):
        return LLMError(
            "模型服务内部错误",
            code="upstream_server_error",
            status_code=502,
            retryable=True,
        )
    if isinstance(exc, APIConnectionError):
        return LLMError(
            "无法连接模型服务",
            code="upstream_connection_error",
            status_code=502,
            retryable=True,
        )
    if isinstance(exc, APIStatusError):
        status = getattr(exc, "status_code", 500)
        retryable = status >= 500 or status == 429
        return LLMError(
            f"模型服务返回异常状态 {status}",
            code="upstream_status_error",
            status_code=502 if status >= 500 else status,
            retryable=retryable,
        )
    return LLMError(
        "调用模型时发生未预期错误",
        code="upstream_unknown_error",
        status_code=502,
        retryable=False,
    )


class LLMClient:
    """对 OpenAI 兼容接口的封装。单次调用由 tenacity 负责重试。"""

    def __init__(self, settings: Settings):
        self._settings = settings
        self._client = AsyncOpenAI(
            api_key=settings.api_key,
            base_url=settings.base_url,
            timeout=settings.timeout_seconds,
            max_retries=0,
        )

    def _retrying(self) -> AsyncRetrying:
        """返回绑定当前 Settings 策略的 tenacity 重试器。"""
        return AsyncRetrying(
            reraise=True, #重试耗尽后，直接抛出最后一次的原始异常
            stop=stop_after_attempt(self._settings.max_attempts),
            wait=wait_exponential(
                multiplier=self._settings.retry_backoff_seconds,
                max=8.0,
            ),
            retry=retry_if_exception(_is_retryable_llm_error),
        )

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
        started = time.perf_counter()
        logger.info(
            "调用模型 alias=%s model=%s messages=%d stream=%s tools=%d",
            model_alias,
            model,
            len(messages),
            stream,
            len(tools or []),
        )

        async def _call():
            return await self._client.chat.completions.create(
                model=model,
                messages=messages,
                tools=tools,
                tool_choice=tool_choice,
                temperature=self._settings.temperature,
                max_tokens=self._settings.max_tokens,
                stream=stream,
            )

        try:
            response: Any = await self._retrying()(_call)
        except LLMError:
            raise
        except Exception as exc:  # 全部收敛成 LLMError
            mapped = _map_exception(exc)
            upstream_detail = ""
            if isinstance(exc, BadRequestError):
                # BadRequestError 通常携带服务端返回的具体原因，例如“模型不存在”或“参数不合法”。
                # 只记日志排查，不回传给前端，避免暴露服务端内部细节。
                upstream_detail = getattr(exc, "message", "") or getattr(exc, "body", "") or str(exc)
            logger.warning(
                "调用模型失败 alias=%s model=%s code=%s retryable=%s upstream_detail=%s",
                model_alias,
                model,
                mapped.code,
                mapped.retryable,
                upstream_detail[:200] if upstream_detail else "",
            )
            raise mapped from exc

        if stream:
            # 流式结果在外层逐条消费，latency/usage 在流结束后补齐
            return response  # type: ignore[return-value]

        latency_ms = int((time.perf_counter() - started) * 1000)
        return self._build_result(response, model_alias, model, latency_ms)

    def _build_result(
        self,
        response,
        model_alias: str,
        model: str,
        latency_ms: int,
    ) -> LLMResult:
        choice = response.choices[0]
        message = choice.message
        content = message.content or ""
        tool_calls = []
        if message.tool_calls:
            for tc in message.tool_calls:
                tool_calls.append(
                    {
                        "id": tc.id,
                        "name": tc.function.name,
                        "arguments": tc.function.arguments or "{}",
                    }
                )

        usage = UsageInfo()
        raw_usage = getattr(response, "usage", None)
        if raw_usage is not None:
            usage.prompt_tokens += int(getattr(raw_usage, "prompt_tokens", 0) or 0)
            usage.completion_tokens += int(
                getattr(raw_usage, "completion_tokens", 0) or 0
            )
            usage.total_tokens += int(getattr(raw_usage, "total_tokens", 0) or 0)

        finish_reason = choice.finish_reason
        if finish_reason == "length":
            raise LLMError(
                f"模型输出被 max_tokens={self._settings.max_tokens} 截断",
                code="output_truncated",
                status_code=502,
                retryable=False,
            )

        logger.info(
            "模型响应 alias=%s model=%s latency_ms=%d finish_reason=%s tokens=%d tool_calls=%d",
            model_alias,
            model,
            latency_ms,
            finish_reason,
            usage.total_tokens,
            len(tool_calls),
        )
        return LLMResult(
            content=content,
            model_alias=model_alias,
            model=model,
            usage=usage,
            latency_ms=latency_ms,
            tool_calls=tool_calls,
        )

    async def stream_complete(
        self,
        *,
        model_alias: str,
        model: str,
        messages: list[dict[str, object]],
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
    ) -> AsyncIterator[LLMResult]:
        """流式产出文本 delta；流结束后产出一条含 usage 的最终结果。

        流式模式下若模型请求工具调用，tool_calls 会在最终结果中一次性返回；
        流式文本由前面的 delta 事件承载。
        """
        started = time.perf_counter()
        collected_content = ""
        collected_tool_calls: list[dict] = []

        async def _open_stream():
            return await self._client.chat.completions.create(
                model=model,
                messages=messages,
                tools=tools,
                tool_choice=tool_choice,
                temperature=self._settings.temperature,
                max_tokens=self._settings.max_tokens,
                stream=True,
            )

        try:
            stream: Any = await self._retrying()(_open_stream)
        except LLMError:
            raise
        except Exception as exc:
            mapped = _map_exception(exc)
            upstream_detail = ""
            if isinstance(exc, BadRequestError):
                upstream_detail = getattr(exc, "message", "") or getattr(exc, "body", "") or str(exc)
            logger.warning(
                "流式调用模型失败 alias=%s model=%s code=%s upstream_detail=%s",
                model_alias,
                model,
                mapped.code,
                upstream_detail[:200] if upstream_detail else "",
            )
            raise mapped from exc

        try:
            async for chunk in stream:
                choice = chunk.choices[0] if chunk.choices else None
                if choice is None:
                    continue
                delta = choice.delta
                if getattr(delta, "content", None):
                    collected_content += delta.content
                    yield LLMResult(
                        content=delta.content,
                        model_alias=model_alias,
                        model=model,
                    )
                if getattr(delta, "tool_calls", None):
                    for tc in delta.tool_calls:
                        idx = tc.index
                        while len(collected_tool_calls) <= idx:
                            collected_tool_calls.append(
                                {"id": "", "name": "", "arguments": ""}
                            )
                        entry = collected_tool_calls[idx]
                        if tc.id:
                            entry["id"] = tc.id
                        if tc.function and tc.function.name:
                            entry["name"] = tc.function.name
                        if tc.function and tc.function.arguments:
                            entry["arguments"] = entry.get("arguments", "") + (
                                tc.function.arguments or ""
                            )

            usage = UsageInfo()
            raw_usage = getattr(chunk, "usage", None)
            if raw_usage is not None:
                usage.prompt_tokens += int(getattr(raw_usage, "prompt_tokens", 0) or 0)
                usage.completion_tokens += int(
                    getattr(raw_usage, "completion_tokens", 0) or 0
                )
                usage.total_tokens += int(getattr(raw_usage, "total_tokens", 0) or 0)

            latency_ms = int((time.perf_counter() - started) * 1000)
            yield LLMResult(
                content="",
                model_alias=model_alias,
                model=model,
                usage=usage,
                latency_ms=latency_ms,
                tool_calls=[c for c in collected_tool_calls if c["name"]],
            )
        except LLMError:
            raise
        except Exception as exc:
            mapped = _map_exception(exc)
            logger.warning(
                "流式消费失败 alias=%s model=%s code=%s",
                model_alias,
                model,
                mapped.code,
            )
            raise mapped from exc
