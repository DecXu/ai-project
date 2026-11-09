"""业务编排：解析模型参数、调用模型、校验输出、有限次数重试。"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass

from pydantic import ValidationError

from .config import Settings
from .llm_client import LLMClient, LLMError
from .prompts import build_messages
from .schemas import ResponseMeta, SalesLeadAnalysis, UsageInfo

logger = logging.getLogger(__name__)

MAX_BACKOFF_SECONDS = 8.0


class ServiceError(RuntimeError):
    """服务层错误，带机器可读的 code 和对应的 HTTP 状态码。"""

    def __init__(self, message: str, *, code: str, status_code: int):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class InputError(ServiceError):
    def __init__(self, message: str):
        super().__init__(message, code="invalid_input", status_code=422)


class OutputInvalidError(ServiceError):
    """模型输出不可用：空内容、非法 JSON、不符合 Schema。"""


@dataclass
class AnalysisOutcome:
    analysis: SalesLeadAnalysis
    meta: ResponseMeta


def _strip_code_fence(text: str) -> str:
    """兜底剥离 Markdown 代码块，部分兼容层会无视 json_object。"""
    if not text.startswith("```"):
        return text
    text = text.removeprefix("```json").removeprefix("```").strip()
    if text.endswith("```"):
        text = text[:-3].strip()
    return text


def parse_analysis(raw_text: str) -> SalesLeadAnalysis:
    """把模型返回的文本解析成结构化对象，失败抛 OutputInvalidError。"""
    if not raw_text or not raw_text.strip():
        raise OutputInvalidError(
            "模型返回内容为空", code="empty_output", status_code=502
        )

    text = _strip_code_fence(raw_text.strip())

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise OutputInvalidError(
            f"模型返回的不是合法 JSON：{exc.msg}（位置 {exc.pos}）",
            code="json_parse_error",
            status_code=502,
        ) from exc

    try:
        return SalesLeadAnalysis.model_validate(data)
    except ValidationError as exc:
        # 只保留前 3 条字段错误，避免响应体过长
        details = "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}"
            for err in exc.errors()[:3]
        )
        raise OutputInvalidError(
            f"模型输出不符合 Schema：{details}",
            code="schema_validation_error",
            status_code=502,
        ) from exc


class AnalysisService:
    """一次分析请求的完整流程。重试策略集中在这里，且次数有限。"""

    def __init__(self, settings: Settings, client: LLMClient | None = None):
        self.settings = settings
        self.client = client or LLMClient(settings)

    async def analyze(
        self,
        record: str,
        requested_model: str | None = None,
        request_id: str = "-",
    ) -> AnalysisOutcome:
        text = record.strip()
        if not text:
            raise InputError("record 不能为空")
        if len(text) > self.settings.max_input_chars:
            raise InputError(
                f"record 超过长度上限 {self.settings.max_input_chars} 字符，当前 {len(text)}"
            )

        model_alias, model = self.settings.resolve_model(requested_model)
        messages = build_messages(text)

        started = time.perf_counter()
        usage = UsageInfo()
        last_error: ServiceError | None = None

        for attempt in range(1, self.settings.max_attempts + 1):
            try:
                result = await self.client.complete_json(
                    model_alias=model_alias, model=model, messages=messages
                )
            except LLMError as exc:
                # 不可重试的错误（鉴权、参数错误）直接失败；其余按次数上限重试
                if not exc.retryable or attempt == self.settings.max_attempts:
                    logger.error(
                        "request_id=%s attempt=%d 调用失败 code=%s",
                        request_id,
                        attempt,
                        exc.code,
                    )
                    raise
                logger.warning(
                    "request_id=%s attempt=%d 可重试错误 code=%s，准备重试",
                    request_id,
                    attempt,
                    exc.code,
                )
                await self._backoff(attempt)
                continue

            # 即使输出不可用，这次调用的 token 也已经消耗，需要计入
            usage.add(
                result.usage.prompt_tokens,
                result.usage.completion_tokens,
                result.usage.total_tokens,
            )

            try:
                analysis = parse_analysis(result.content)
            except OutputInvalidError as exc:
                last_error = exc
                if attempt == self.settings.max_attempts:
                    logger.error(
                        "request_id=%s attempt=%d 输出不可用 code=%s",
                        request_id,
                        attempt,
                        exc.code,
                    )
                    raise
                logger.warning(
                    "request_id=%s attempt=%d 输出不可用 code=%s，准备重试",
                    request_id,
                    attempt,
                    exc.code,
                )
                await self._backoff(attempt)
                continue

            latency_ms = int((time.perf_counter() - started) * 1000)
            logger.info(
                "request_id=%s 分析完成 alias=%s model=%s attempt=%d latency_ms=%d tokens=%d",
                request_id,
                model_alias,
                model,
                attempt,
                latency_ms,
                usage.total_tokens,
            )
            return AnalysisOutcome(
                analysis=analysis,
                meta=ResponseMeta(
                    model_alias=model_alias,
                    model=model,
                    latency_ms=latency_ms,
                    usage=usage,
                    attempts=attempt,
                    request_id=request_id,
                ),
            )

        # 循环正常结束时必然已在最后一轮 raise，这里只是兜底
        raise last_error or ServiceError(
            "分析失败", code="unknown_error", status_code=500
        )

    async def _backoff(self, attempt: int) -> None:
        """指数退避，并设置上限，避免重试把请求拖得过久。"""
        delay = min(
            self.settings.retry_backoff_seconds * (2 ** (attempt - 1)),
            MAX_BACKOFF_SECONDS,
        )
        if delay > 0:
            await asyncio.sleep(delay)
