"""Query Rewrite：调用文本模型把口语化问题改写成更利于检索的查询。

改写不改变用户的真实意图，只是补充设备型号、故障代码、同义词与专业术语，
并输出关键词列表供 BM25 关键词检索使用。改写失败时回退到原始问题（fail-open）。
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Callable

from openai import OpenAI

logger = logging.getLogger(__name__)

QUERY_REWRITE_PROMPT = """
你是企业知识库检索助手。

请根据用户的问题生成更适合知识库检索的查询表达。

要求：
1. 保留用户提供的设备型号和故障代码。
2. 不允许编造用户没有提供的设备信息。
3. 保留问题的核心意图。
4. 补充合理的同义词和相关专业术语。
5. 不要回答用户问题，只生成检索查询。
6. 输出合法 JSON，不要包含多余文字。

输出格式：
{{
  "original_query": "...",
  "rewritten_query": "...",
  "keywords": ["...", "..."]
}}

用户问题：
{question}
""".strip()

_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)

ChatFn = Callable[[str, str], str]


@dataclass(slots=True)
class RewriteResult:
    original_query: str
    rewritten_query: str
    keywords: list[str] = field(default_factory=list)
    used_model: str = ""
    applied: bool = True
    error: str = ""

    def to_dict(self) -> dict:
        return {
            "original_query": self.original_query,
            "rewritten_query": self.rewritten_query,
            "keywords": self.keywords,
            "used_model": self.used_model,
            "applied": self.applied,
            "error": self.error,
        }


def _parse_rewrite_response(raw: str, question: str) -> RewriteResult:
    """从模型返回中解析 JSON，必要时做容错提取。"""
    text = (raw or "").strip()
    match = _JSON_BLOCK.search(text)
    if match:
        text = match.group(0)
    payload = json.loads(text)

    rewritten = str(payload.get("rewritten_query") or "").strip() or question
    keywords = payload.get("keywords") or []
    if not isinstance(keywords, list):
        keywords = [str(keywords)]
    keywords = [str(item).strip() for item in keywords if str(item).strip()]
    return RewriteResult(
        original_query=str(payload.get("original_query") or question).strip() or question,
        rewritten_query=rewritten,
        keywords=keywords,
    )


class QueryRewriter:
    """可注入模型的查询改写器。chat_fn 便于测试与替换。"""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        timeout: float = 30.0,
        temperature: float = 0.1,
        fail_open: bool = True,
        chat_fn: ChatFn | None = None,
    ):
        self.api_key = api_key
        self.base_url = base_url
        self.model = model
        self.timeout = timeout
        self.temperature = temperature
        self.fail_open = fail_open
        self._chat_fn = chat_fn
        self._client: OpenAI | None = None

    @property
    def client(self) -> OpenAI:
        if self._client is None:
            self._client = OpenAI(
                api_key=self.api_key or "missing",
                base_url=self.base_url,
                timeout=self.timeout,
            )
        return self._client

    def _default_chat(self, prompt: str, model_id: str) -> str:
        response = self.client.chat.completions.create(
            model=model_id,
            messages=[{"role": "user", "content": prompt}],
            temperature=self.temperature,
        )
        choices = getattr(response, "choices", None)
        if not choices:
            raise RuntimeError("改写模型没有返回内容")
        return (choices[0].message.content or "").strip()

    def rewrite(self, question: str) -> RewriteResult:
        question = (question or "").strip()
        if not question:
            return RewriteResult(original_query="", rewritten_query="", applied=False)

        prompt = QUERY_REWRITE_PROMPT.format(question=question)
        try:
            chat = self._chat_fn or self._default_chat
            raw = chat(prompt, self.model)
            result = _parse_rewrite_response(raw, question)
            result.used_model = self.model
            return result
        except Exception as exc:  # 网络、鉴权、解析失败统一收敛
            logger.warning("查询改写失败，回退原始问题：%s", exc)
            if not self.fail_open:
                raise
            return RewriteResult(
                original_query=question,
                rewritten_query=question,
                keywords=[],
                used_model=self.model,
                applied=False,
                error=str(exc),
            )
