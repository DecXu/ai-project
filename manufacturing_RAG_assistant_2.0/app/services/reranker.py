"""Reranker：调用 qwen3-rerank 云端模型对候选片段做精排。

粗排（向量 + BM25 → RRF）追求召回，重排（rerank）追求精度：
用交叉编码思路逐对计算「问题 - 片段」的相关性，把真正相关的片段顶到最前。

接口沿用 DashScope 文本重排 REST 协议：
    POST {rerank_base_url}
    Authorization: Bearer <api_key>
    {
      "model": "qwen3-rerank",
      "input": {"query": "...", "documents": ["...", "..."]},
      "parameters": {"return_documents": false, "top_n": 5}
    }
响应（原生或兼容模式）：
    {"output": {"results": [{"index": 0, "relevance_score": 0.98}, ...]}}
    {"results": [{"index": 0, "relevance_score": 0.98}, ...]}
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import httpx

logger = logging.getLogger(__name__)


class RerankError(RuntimeError):
    """重排调用失败。"""


@dataclass(slots=True)
class RerankHit:
    index: int
    relevance_score: float


@dataclass(slots=True)
class RerankResult:
    hits: list[RerankHit] = field(default_factory=list)
    applied: bool = True
    error: str = ""

    def to_dict(self) -> dict:
        return {
            "applied": self.applied,
            "error": self.error,
            "hits": [
                {"index": hit.index, "relevance_score": hit.relevance_score}
                for hit in self.hits
            ],
        }


class RerankerClient:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str = "qwen3-rerank",
        timeout: float = 30.0,
        fail_open: bool = True,
    ):
        self.api_key = api_key
        self.base_url = base_url
        self.model = model
        self.timeout = timeout
        self.fail_open = fail_open

    @staticmethod
    def _extract_results(payload: dict) -> list[dict]:
        if isinstance(payload.get("output"), dict) and "results" in payload["output"]:
            return payload["output"]["results"] or []
        if "results" in payload:
            return payload["results"] or []
        return []

    def rerank(
        self,
        query: str,
        documents: list[str],
        top_n: int | None = None,
    ) -> RerankResult:
        if not documents:
            return RerankResult(hits=[], applied=False)
        if not self.api_key:
            message = "未配置 rerank 所需的 API Key"
            if not self.fail_open:
                raise RerankError(message)
            logger.warning("%s，跳过重排", message)
            return RerankResult(hits=[], applied=False, error=message)

        body = {
            "model": self.model,
            "input": {"query": query, "documents": documents},
            "parameters": {
                "return_documents": False,
                **({"top_n": top_n} if top_n else {}),
            },
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(self.base_url, json=body, headers=headers)
                response.raise_for_status()
                payload = response.json()
        except Exception as exc:  # 网络、鉴权、限流、解析失败统一收敛
            logger.exception("重排调用失败 model=%s", self.model)
            if not self.fail_open:
                raise RerankError(f"重排调用失败：{exc}") from exc
            return RerankResult(hits=[], applied=False, error=str(exc))

        results = self._extract_results(payload)
        if not results:
            message = "重排接口没有返回结果"
            if not self.fail_open:
                raise RerankError(message)
            return RerankResult(hits=[], applied=False, error=message)

        hits: list[RerankHit] = []
        for item in results:
            try:
                index = int(item.get("index"))
            except (TypeError, ValueError):
                continue
            score = float(item.get("relevance_score", item.get("score", 0.0)) or 0.0)
            if 0 <= index < len(documents):
                hits.append(RerankHit(index=index, relevance_score=score))

        hits.sort(key=lambda hit: hit.relevance_score, reverse=True)
        return RerankResult(hits=hits, applied=bool(hits))
