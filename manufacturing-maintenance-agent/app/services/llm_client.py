"""LLM 客户端：封装 OpenAI 兼容接口，供 Agent 控制器调用。

支持注入底层 OpenAI 客户端（client），便于离线测试。
"""

from typing import Any

from openai import OpenAI

from ..config import Settings


class LLMClient:
    def __init__(self, settings: Settings, client: OpenAI | None = None):
        self.settings = settings
        self._client = client

    @property
    def client(self) -> OpenAI:
        if self._client is None:
            self._client = OpenAI(
                api_key=self.settings.llm_api_key or "missing",
                base_url=self.settings.llm_base_url,
                timeout=self.settings.llm_timeout,
            )
        return self._client

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        """发起一次对话补全，返回 {message, model_alias, model_id, usage}。"""
        alias, model_id = self.settings.resolve_model(model)

        kwargs: dict[str, Any] = {
            "model": model_id,
            "messages": messages,
            "temperature": self.settings.llm_temperature
            if temperature is None
            else temperature,
            "max_tokens": self.settings.llm_max_tokens
            if max_tokens is None
            else max_tokens,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        response = self.client.chat.completions.create(**kwargs)
        choices = getattr(response, "choices", None)
        if not choices:
            raise RuntimeError("模型没有返回任何结果")

        usage_obj = getattr(response, "usage", None)
        usage = {
            "prompt_tokens": int(getattr(usage_obj, "prompt_tokens", 0) or 0),
            "completion_tokens": int(getattr(usage_obj, "completion_tokens", 0) or 0),
            "total_tokens": int(getattr(usage_obj, "total_tokens", 0) or 0),
        }
        return {
            "message": choices[0].message,
            "model_alias": alias,
            "model_id": model_id,
            "usage": usage,
        }
