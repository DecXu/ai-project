"""BM25 关键词检索：用 jieba 分词后做词频排序，与向量检索形成互补。

BM25 对设备型号、故障代码、专有名词等精确关键词尤其敏感，
可以弥补纯向量检索在术语匹配上的不足。
"""

from __future__ import annotations

import logging

import jieba
from rank_bm25 import BM25Okapi

logger = logging.getLogger(__name__)


def _tokenize(text: str) -> list[str]:
    """中文分词并过滤纯空白 token。"""
    return [token for token in jieba.cut(text or "") if token.strip()]


class BM25Retriever:
    """基于 rank_bm25 的关键词检索器，语料为向量库中的全部片段。"""

    def __init__(self, documents: list[dict]):
        self.documents: list[dict] = []
        self.tokenized_docs: list[list[str]] = []
        self.bm25: BM25Okapi | None = None
        self.build(documents)

    def build(self, documents: list[dict]) -> None:
        """（重新）构建倒排索引。documents 需包含 content 与 metadata。"""
        self.documents = [
            {
                "chunk_id": doc.get("chunk_id") or (doc.get("metadata") or {}).get("chunk_id", ""),
                "content": doc.get("content", ""),
                "metadata": doc.get("metadata") or {},
            }
            for doc in documents
            if (doc.get("content") or "").strip()
        ]
        self.tokenized_docs = [_tokenize(doc["content"]) for doc in self.documents]
        if self.tokenized_docs:
            self.bm25 = BM25Okapi(self.tokenized_docs)
        else:
            self.bm25 = None
        logger.info("BM25 索引已构建，语料片段数=%d", len(self.documents))

    @property
    def size(self) -> int:
        return len(self.documents)

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        """返回按 BM25 分数降序的片段，排除分数为 0 的无关键词命中项。"""
        if self.bm25 is None or not self.documents:
            return []

        tokens = _tokenize(query)
        if not tokens:
            return []

        scores = self.bm25.get_scores(tokens)
        ranked = sorted(
            range(len(scores)),
            key=lambda index: scores[index],
            reverse=True,
        )

        results: list[dict] = []
        for index in ranked:
            score = float(scores[index])
            if score <= 0:
                continue
            document = self.documents[index]
            results.append(
                {
                    "chunk_id": document["chunk_id"],
                    "content": document["content"],
                    "metadata": document["metadata"],
                    "score": score,
                }
            )
            if len(results) >= top_k:
                break
        return results
