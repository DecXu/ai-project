"""LLM 调用封装：错误分类、耗时统计、token 用量。

设计要点：
- 单次调用只发一次请求，重试由 service 层统一决策，避免两层重试叠加放大调用量；
- 所有异常收敛成 LLMError，带 code / status_code / retryable，供 API 层映射成 HTTP 状态码；
- 日志只记录模型别名、模型 ID、耗时、用量，绝不记录 api_key。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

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
            "上游限流，请稍后重试", code="upstream_rate_limited", status_code=429, retryable=True
        )
    if isinstance(exc, AuthenticationError):
        # 不回传上游原文，避免泄漏密钥相关细节
        return LLMError(
            "模型服务鉴权失败", code="upstream_auth_failed", status_code=502, retryable=False
        )
    if isinstance(exc, BadRequestError):
        return LLMError(
            "请求参数被模型服务拒绝", code="upstream_bad_request", status_code=400, retryable=False
        )
    if isinstance(exc, InternalServerError):
        return LLMError(
            "模型服务内部错误", code="upstream_server_error", status_code=502, retryable=True
        )
    if isinstance(exc, APIConnectionError):
        return LLMError(
            "无法连接模型服务", code="upstream_connection_error", status_code=502, retryable=True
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
        "调用模型时发生未预期错误", code="upstream_unknown_error", status_code=502, retryable=False
    )


class LLMClient:
    """对 OpenAI 兼容接口的最小封装，单次调用，不做重试。"""

    def __init__(self, settings: Settings):
        self._settings = settings
        # max_retries=0：SDK 自带的重试关闭，重试策略集中在 service 层
        self._client = AsyncOpenAI(
            api_key=settings.api_key,
            base_url=settings.base_url,
            timeout=settings.timeout_seconds,
            max_retries=0,
        )

    async def complete_json(
        self, *, model_alias: str, model: str, messages: list[dict[str, str]]
    ) -> LLMResult:
        started = time.perf_counter()
        logger.info(
            "调用模型 alias=%s model=%s messages=%d max_tokens=%d",
            model_alias,
            model,
            len(messages),
            self._settings.max_tokens,
        )
        try:
            response = await self._client.chat.completions.create(
                model=model,
                messages=messages,
                response_format={"type": "json_object"},
                temperature=self._settings.temperature,
                max_tokens=self._settings.max_tokens,
            )
        except Exception as exc:  # 全部收敛成 LLMError，不向上抛 SDK 异常
            mapped = _map_exception(exc)
            logger.warning(
                "调用模型失败 alias=%s model=%s code=%s retryable=%s",
                model_alias,
                model,
                mapped.code,
                mapped.retryable,
            )
            raise mapped from exc

        latency_ms = int((time.perf_counter() - started) * 1000)
        content = response.choices[0].message.content or ""
        usage = UsageInfo()
        raw_usage = getattr(response, "usage", None)
        if raw_usage is not None:
            usage.add(
                getattr(raw_usage, "prompt_tokens", 0) or 0,
                getattr(raw_usage, "completion_tokens", 0) or 0,
                getattr(raw_usage, "total_tokens", 0) or 0,
            )

        finish_reason = response.choices[0].finish_reason
        logger.info(
            "模型响应 alias=%s model=%s latency_ms=%d finish_reason=%s tokens=%d",
            model_alias,
            model,
            latency_ms,
            finish_reason,
            usage.total_tokens,
        )

        if finish_reason == "length":
            # 截断的输出必然是不完整 JSON，提前给出明确错误，避免下游报解析错误
            raise LLMError(
                f"模型输出被 max_tokens={self._settings.max_tokens} 截断",
                code="output_truncated",
                status_code=502,
                retryable=False,
            )

        return LLMResult(
            content=content,
            model_alias=model_alias,
            model=model,
            usage=usage,
            latency_ms=latency_ms,
        )
