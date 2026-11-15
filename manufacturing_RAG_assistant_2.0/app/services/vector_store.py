"""Chroma 向量库封装：持久化、批量写入与相似度检索。"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import chromadb

logger = logging.getLogger(__name__)

_UPSERT_BATCH_SIZE = 500


class VectorStore:
    def __init__(
        self,
        path: str | Path,
        collection_name: str,
        distance: str = "cosine",
    ):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        self.collection_name = collection_name
        self.distance = distance
        self._client = chromadb.PersistentClient(path=str(self.path))
        self._collection = self._get_or_create_collection()

    def _get_or_create_collection(self):
        return self._client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": self.distance},
        )

    @staticmethod
    def _sanitize_metadata(metadata: dict) -> dict:
        return {key: value for key, value in metadata.items() if value is not None}

    def upsert(
        self,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict],
        embeddings: list[list[float]],
    ) -> int:
        if not ids:
            return 0
        if not (len(ids) == len(documents) == len(metadatas) == len(embeddings)):
            raise ValueError("ids / documents / metadatas / embeddings 数量必须一致")

        written = 0
        for start in range(0, len(ids), _UPSERT_BATCH_SIZE):
            end = start + _UPSERT_BATCH_SIZE
            self._collection.upsert(
                ids=ids[start:end],
                documents=documents[start:end],
                metadatas=[self._sanitize_metadata(item) for item in metadatas[start:end]],
                embeddings=embeddings[start:end],
            )
            written += len(ids[start:end])
        logger.info("写入向量库 collection=%s 数量=%d", self.collection_name, written)
        return written

    def query(self, embedding: list[float], top_k: int) -> list[dict[str, Any]]:
        result = self._collection.query(
            query_embeddings=[embedding],
            n_results=max(1, top_k),
            include=["documents", "metadatas", "distances"],
        )
        ids = (result.get("ids") or [[]])[0]
        if not ids:
            return []
        documents = (result.get("documents") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]

        hits: list[dict[str, Any]] = []
        for index, chunk_id in enumerate(ids):
            hits.append(
                {
                    "chunk_id": chunk_id,
                    "content": documents[index] if index < len(documents) else "",
                    "metadata": metadatas[index] if index < len(metadatas) else {},
                    "distance": float(distances[index]) if index < len(distances) else 0.0,
                }
            )
        return hits

    def get_all(self) -> list[dict[str, Any]]:
        """取出集合内全部片段，供 BM25 等需要全量语料的检索器使用。"""
        result = self._collection.get(include=["documents", "metadatas"])
        ids = result.get("ids") or []
        documents = result.get("documents") or []
        metadatas = result.get("metadatas") or []
        items: list[dict[str, Any]] = []
        for index, chunk_id in enumerate(ids):
            items.append(
                {
                    "chunk_id": chunk_id,
                    "content": documents[index] if index < len(documents) else "",
                    "metadata": metadatas[index] if index < len(metadatas) else {},
                }
            )
        return items

    def has_document(self, document_id: str) -> bool:
        result = self._collection.get(
            where={"document_id": document_id},
            limit=1,
            include=["metadatas"],
        )
        return bool(result.get("ids"))

    def delete_document(self, document_id: str) -> None:
        self._collection.delete(where={"document_id": document_id})

    def count(self) -> int:
        return int(self._collection.count())

    def reset(self) -> None:
        try:
            self._client.delete_collection(name=self.collection_name)
        except Exception:  # 集合不存在时忽略
            logger.debug("集合不存在，跳过删除 collection=%s", self.collection_name)
        self._collection = self._get_or_create_collection()
        logger.warning("已清空向量库 collection=%s", self.collection_name)
