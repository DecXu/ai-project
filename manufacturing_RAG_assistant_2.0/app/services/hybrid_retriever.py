"""混合检索：向量语义召回 + BM25 关键词召回，再用 RRF 融合排序。

向量检索擅长语义相近但字面不同的表达；BM25 擅长设备型号、故障代码等
精确关键词。两路各自召回候选后，用 Reciprocal Rank Fusion（RRF）按名次
而非分数融合，避免不同量纲的分数难以直接相加的问题。
"""

from __future__ import annotations

import logging

from .bm25_retriever import BM25Retriever
from .retriever import RetrievedChunk, Retriever
from .rrf import reciprocal_rank_fusion
from .vector_store import VectorStore

logger = logging.getLogger(__name__)


class HybridRetriever:
    def __init__(
        self,
        vector_retriever: Retriever,
        vector_store: VectorStore,
        vector_candidate_k: int = 20,
        bm25_candidate_k: int = 20,
        rrf_k: int = 60,
        default_top_k: int = 5,
        max_top_k: int = 20,
    ):
        self.vector_retriever = vector_retriever
        self.vector_store = vector_store
        self.vector_candidate_k = max(1, vector_candidate_k)
        self.bm25_candidate_k = max(1, bm25_candidate_k)
        self.rrf_k = max(1, rrf_k)
        self.default_top_k = default_top_k
        self.max_top_k = max_top_k
        self.bm25 = BM25Retriever([])
        self._bm25_corpus_size = -1

    def _normalize_top_k(self, top_k: int | None) -> int:
        value = top_k or self.default_top_k
        return max(1, min(int(value), self.max_top_k))

    def _ensure_bm25(self) -> None:
        """语料数量变化时（有新文档入库）重建 BM25 索引。"""
        size = self.vector_store.count()
        if size != self._bm25_corpus_size:
            self.bm25.build(self.vector_store.get_all())
            self._bm25_corpus_size = size

    def refresh(self) -> None:
        """强制重建 BM25 索引。"""
        self.bm25.build(self.vector_store.get_all())
        self._bm25_corpus_size = self.vector_store.count()

    def retrieve(
        self,
        query: str,
        top_k: int | None = None,
        keywords: list[str] | None = None,
    ) -> list[RetrievedChunk]:
        query = (query or "").strip()
        if not query:
            raise ValueError("检索问题不能为空")

        top_k = self._normalize_top_k(top_k)
        self._ensure_bm25()

        # 1) 向量语义召回
        vector_chunks = self.vector_retriever.retrieve(query, self.vector_candidate_k)
        vector_list = [chunk.to_dict() for chunk in vector_chunks]

        # 2) BM25 关键词召回（在改写后的查询上叠加关键词）
        bm25_query = query
        if keywords:
            bm25_query = f"{query} {' '.join(keywords)}".strip()
        bm25_list = self.bm25.search(bm25_query, self.bm25_candidate_k)

        scores: dict[str, dict[str, float]] = {}
        for item in vector_list:
            scores.setdefault(item["chunk_id"], {})["vector_score"] = item["score"]
        for item in bm25_list:
            scores.setdefault(item["chunk_id"], {})["bm25_score"] = item["score"]

        result_lists = [items for items in (vector_list, bm25_list) if items]
        if not result_lists:
            return []

        # 3) RRF 融合
        fused = reciprocal_rank_fusion(result_lists, k=self.rrf_k, top_n=top_k)

        chunks: list[RetrievedChunk] = []
        for item in fused:
            chunk_id = item["chunk_id"]
            chunk_scores = scores.get(chunk_id, {})
            chunks.append(
                RetrievedChunk(
                    chunk_id=chunk_id,
                    content=item.get("content", ""),
                    metadata=item.get("metadata") or {},
                    score=round(float(item.get("rrf_score", 0.0)), 6),
                    distance=0.0,
                    vector_score=_maybe_round(chunk_scores.get("vector_score")),
                    bm25_score=_maybe_round(chunk_scores.get("bm25_score")),
                    rrf_score=round(float(item.get("rrf_score", 0.0)), 6),
                    retrieval="hybrid",
                )
            )
        return chunks


def _maybe_round(value: float | None) -> float | None:
    return round(float(value), 4) if value is not None else None
