"""向量检索：问题向量化后在 Chroma 中做 Top-K 相似度检索。"""

from __future__ import annotations

from dataclasses import dataclass

from .embedding_client import EmbeddingClient
from .vector_store import VectorStore


@dataclass(slots=True)
class RetrievedChunk:
    chunk_id: str
    content: str
    metadata: dict
    score: float
    distance: float = 0.0
    vector_score: float | None = None
    bm25_score: float | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None
    retrieval: str = "vector"

    def to_dict(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "content": self.content,
            "metadata": self.metadata,
            "score": self.score,
            "distance": self.distance,
            "vector_score": self.vector_score,
            "bm25_score": self.bm25_score,
            "rrf_score": self.rrf_score,
            "rerank_score": self.rerank_score,
            "retrieval": self.retrieval,
        }


class Retriever:
    def __init__(
        self,
        embedding_client: EmbeddingClient,
        vector_store: VectorStore,
        default_top_k: int = 5,
        max_top_k: int = 20,
        min_score: float = 0.0,
    ):
        self.embedding_client = embedding_client
        self.vector_store = vector_store
        self.default_top_k = default_top_k
        self.max_top_k = max_top_k
        self.min_score = min_score

    def _normalize_top_k(self, top_k: int | None) -> int:
        value = top_k or self.default_top_k
        return max(1, min(int(value), self.max_top_k))

    def retrieve(
        self,
        query: str,
        top_k: int | None = None,
        keywords: list[str] | None = None,  # 保留统一签名，纯向量检索忽略关键词
    ) -> list[RetrievedChunk]:
        query = (query or "").strip()
        if not query:
            raise ValueError("检索问题不能为空")

        top_k = self._normalize_top_k(top_k)
        query_vector = self.embedding_client.embed_texts([query])[0]
        hits = self.vector_store.query(query_vector, top_k)

        chunks: list[RetrievedChunk] = []
        for hit in hits:
            distance = float(hit.get("distance", 0.0))
            score = round(max(0.0, min(1.0, 1.0 - distance)), 4)
            if score < self.min_score:
                continue
            chunks.append(
                RetrievedChunk(
                    chunk_id=hit.get("chunk_id", ""),
                    content=hit.get("content", ""),
                    metadata=hit.get("metadata") or {},
                    score=score,
                    distance=round(distance, 4),
                    vector_score=score,
                )
            )
        chunks.sort(key=lambda item: item.score, reverse=True)
        return chunks[:top_k]
