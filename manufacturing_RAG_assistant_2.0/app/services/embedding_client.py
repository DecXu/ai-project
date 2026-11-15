"""Embedding 客户端：调用 OpenAI 兼容接口批量向量化。"""

from __future__ import annotations

import logging

from openai import OpenAI

logger = logging.getLogger(__name__)


class EmbeddingError(RuntimeError):
    """Embedding 调用失败。"""


class EmbeddingClient:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        batch_size: int = 10,
        timeout: float = 60.0,
    ):
        self.api_key = api_key
        self.model = model
        self.batch_size = max(1, batch_size)
        self._client = OpenAI(api_key=api_key or "missing", base_url=base_url, timeout=timeout)

    def _check_api_key(self) -> None:
        if not self.api_key:
            raise EmbeddingError("未配置 DASHSCOPE_API_KEY，无法调用向量模型")

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        self._check_api_key()

        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start : start + self.batch_size]
            try:
                response = self._client.embeddings.create(model=self.model, input=batch)
            except Exception as exc:  # 网络、鉴权、限流统一收敛
                logger.exception("向量化失败 model=%s batch=%d", self.model, len(batch))
                raise EmbeddingError(f"向量化失败：{exc}") from exc

            data = sorted(response.data, key=lambda item: item.index)
            if len(data) != len(batch):
                raise EmbeddingError(
                    f"向量数量不匹配：期望 {len(batch)}，实际 {len(data)}"
                )
            for item in data:
                vector = list(item.embedding)
                if not vector:
                    raise EmbeddingError("向量模型返回了空向量")
                vectors.append(vector)
        return vectors
