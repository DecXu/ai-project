"""LLM 调用封装：统一异常处理、日志与 token 用量统计。"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from openai import OpenAI

from .config import ModelConfig

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """调用模型失败时抛出，消息可直接展示给用户。"""


@dataclass
class Usage:
    """token 用量统计。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    requests: int = 0

    def add(
        self, prompt_tokens: int, completion_tokens: int, total_tokens: int
    ) -> None:
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.total_tokens += total_tokens
        self.requests += 1

    def merge(self, other: Usage) -> None:
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.total_tokens += other.total_tokens
        self.requests += other.requests

    def as_dict(self) -> dict[str, int]:
        return {
            "requests": self.requests,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }

    def __str__(self) -> str:
        return (
            f"{self.requests} 次请求 / prompt {self.prompt_tokens} + "
            f"completion {self.completion_tokens} = {self.total_tokens} tokens"
        )


@dataclass
class ChatResult:
    reply: str
    model_alias: str
    model: str
    usage: Usage = field(default_factory=Usage)


class LLMClient:
    """屏蔽 OpenAI SDK 细节，统一返回 ChatResult 并累计每个模型的用量。"""

    def __init__(self, api_key: str, base_url: str, timeout: float = 60.0):
        self._client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout)
        self._usage_by_model: dict[str, Usage] = {}

    def usage_for(self, model_alias: str) -> Usage:
        return self._usage_by_model.setdefault(model_alias, Usage())

    def total_usage(self) -> Usage:
        total = Usage()
        for usage in self._usage_by_model.values():
            total.merge(usage)
        return total

    def chat(
        self, model_config: ModelConfig, messages: list[dict[str, str]]
    ) -> ChatResult:
        logger.info(
            "请求模型 alias=%s model=%s messages=%d",
            model_config.alias,
            model_config.model,
            len(messages),
        )
        try:
            response = self._client.chat.completions.create(
                model=model_config.model,
                messages=messages,
                temperature=model_config.temperature,
            )
        except Exception as exc:  # 网络、鉴权、限流、超时都收敛成一种可展示的错误
            logger.exception(
                "调用模型失败 alias=%s model=%s", model_config.alias, model_config.model
            )
            raise LLMError(f"调用模型「{model_config.alias}」失败：{exc}") from exc

        choices = getattr(response, "choices", None)
        if not choices:
            logger.error("模型返回空结果 alias=%s", model_config.alias)
            raise LLMError(f"模型「{model_config.alias}」没有返回任何结果")

        reply = (choices[0].message.content or "").strip()
        if not reply:
            logger.warning("模型返回空内容 alias=%s", model_config.alias)
            raise LLMError(f"模型「{model_config.alias}」返回了空内容，请重试")

        usage = Usage()
        raw_usage = getattr(response, "usage", None)
        # 部分兼容层（自建代理、vLLM 等）不返回 usage，缺失时按 0 计，不影响正常对话
        if raw_usage is not None:
            usage.add(
                getattr(raw_usage, "prompt_tokens", 0) or 0,
                getattr(raw_usage, "completion_tokens", 0) or 0,
                getattr(raw_usage, "total_tokens", 0) or 0,
            )
        self.usage_for(model_config.alias).merge(usage)
        logger.info(
            "响应完成 alias=%s tokens=%s 用量累计=%s",
            model_config.alias,
            usage.total_tokens,
            self.usage_for(model_config.alias),
        )
        return ChatResult(
            reply=reply,
            model_alias=model_config.alias,
            model=model_config.model,
            usage=usage,
        )
