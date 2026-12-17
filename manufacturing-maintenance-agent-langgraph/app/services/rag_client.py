"""RAG 检索适配：只返回原始证据片段，不生成答案。

支持三种后端：
- http      : 调用 RAG 服务 POST /rag/retrieve（默认，需先启动 RAG 服务）
- simulated : 本地模拟语料 data/simulated_docs.json（离线演示/学习）
auto 会先试 http，失败再回退 simulated。
"""

import atexit
import json
import logging
import re
import threading
from pathlib import Path
from typing import Any

from ..config import Settings, get_settings

logger = logging.getLogger(__name__)

_DOC_TYPE_BY_PREFIX = {
    "OP": "manual",
    "MT": "repair",
    "FC": "fault_code",
    "SOP": "sop",
    "FAQ": "faq",
}
_ASCII_TOKEN = re.compile(r"[a-z0-9][a-z0-9\-]+")


class RagClient:
    def __init__(
        self, settings: Settings | None = None, http_client: Any | None = None
    ):
        self.settings = settings or get_settings()
        self.mode = self.settings.rag_mode
        self._http_client = http_client
        self._registry = self._load_json(self.settings.resolved_equipment_registry_path)
        self._sim_docs = (
            self._load_json(self.settings.resolved_simulated_docs_path) or []
        )

    # ---- 生命周期：确保内部 httpx.Client 被正确关闭，避免连接泄漏 ----
    def close(self) -> None:
        """关闭底层 HTTP 连接池（幂等）。"""
        client, self._http_client = self._http_client, None
        if client is not None:
            try:
                client.close()
            except Exception as exc:  # noqa: BLE001
                logger.warning("关闭 RAG HTTP 客户端失败：%s", exc)

    def __enter__(self) -> "RagClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    @staticmethod
    def _load_json(path: Path) -> Any:
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("加载数据失败 %s：%s", path, exc)
            return None

    # ---- 元数据解析 ----
    @staticmethod
    def _doc_id_of(document_id: str, chunk_id: str = "") -> str:
        source = document_id or chunk_id
        return source.split("_")[0] if source else ""

    @staticmethod
    def _doc_type_of(doc_id: str) -> str | None:
        return _DOC_TYPE_BY_PREFIX.get((doc_id or "").split("-")[0].upper())

    def _equipment_of(self, text: str) -> str | None:
        for eq in self._registry or {}:
            if eq in (text or ""):
                return eq
        return None

    def _equipment_type(self, equipment_id: str | None) -> str | None:
        return (
            (self._registry.get(equipment_id) or {}).get("type")
            if equipment_id and self._registry
            else None
        )

    # ---- 检索 ----
    def search(
        self,
        query: str,
        top_k: int = 5,
        doc_type: str | None = None,
        equipment_type: str | None = None,
    ) -> list[dict[str, Any]]:
        top_k = max(1, min(int(top_k), 20))
        backends = {
            "http": [self._search_http],
            "simulated": [self._search_simulated],
            "auto": [self._search_http, self._search_simulated],
        }.get(self.mode, [self._search_http, self._search_simulated])

        for backend in backends:
            try:
                results = backend(query, top_k, doc_type, equipment_type)
            except Exception as exc:  # noqa: BLE001
                logger.warning("RAG 后端失败：%s", exc)
                if self.mode not in {"auto"}:
                    raise
                continue
            if results or self.mode != "auto":
                return results
        return []

    def _get_http(self) -> Any:
        if self._http_client is None:
            import httpx

            self._http_client = httpx.Client(timeout=self.settings.rag_timeout)
        return self._http_client

    def _search_http(
        self, query, top_k, doc_type, equipment_type
    ) -> list[dict[str, Any]]:
        url = self.settings.rag_base_url.rstrip("/") + "/rag/retrieve"
        payload = {
            "query": query,
            "top_k": max(top_k, self.settings.rag_search_candidate_k),
            "use_rewrite": self.settings.rag_use_query_rewrite,
            "use_rerank": True,
        }
        resp = self._get_http().post(url, json=payload)
        resp.raise_for_status()
        items = (resp.json() or {}).get("results", [])
        return self._finalize(items, query, top_k, doc_type, equipment_type)

    def _finalize(
        self, items, query, top_k, doc_type, equipment_type
    ) -> list[dict[str, Any]]:
        query_eq = self._equipment_of(query)
        out: list[dict[str, Any]] = []
        for item in items:
            doc_id = item.get("doc_id") or self._doc_id_of(
                item.get("document_id", ""), item.get("chunk_id", "")
            )
            item_doc_type = item.get("doc_type") or self._doc_type_of(doc_id)
            if doc_type and item_doc_type != doc_type:
                continue
            equipment_id = item.get("equipment_id") or self._equipment_of(
                f"{item.get('document_id', '')} {item.get('source', '')}"
            )
            if query_eq and equipment_id and equipment_id != query_eq:
                continue
            if equipment_type:
                et = self._equipment_type(equipment_id)
                if et is not None and et != equipment_type:
                    continue
            score = item.get("rerank_score")
            score = score if score is not None else item.get("score")
            out.append(
                {
                    "doc_id": doc_id,
                    "page": item.get("page"),
                    "equipment_id": equipment_id,
                    "doc_type": item_doc_type,
                    "section": item.get("section", "") or "",
                    "content": item.get("content", ""),
                    "score": round(float(score), 4) if score is not None else None,
                    "is_simulated": bool(item.get("is_simulated", False)),
                }
            )
            if len(out) >= top_k:
                break
        return out

    def _sim_score(self, query: str, doc: dict[str, Any]) -> float:
        lowered = (query or "").lower()
        keywords = [str(k).lower() for k in doc.get("keywords", [])]
        matched = sum(1 for k in keywords if k in lowered)
        if doc.get("equipment_id") and doc["equipment_id"].lower() in lowered:
            matched += 1
        content = (doc.get("content", "") or "").lower()
        token_hits = sum(1 for t in set(_ASCII_TOKEN.findall(lowered)) if t in content)
        if matched == 0 and token_hits == 0:
            return 0.0
        return min(round((matched + 0.5 * token_hits) / (len(keywords) + 2), 4), 0.99)

    def _search_simulated(
        self, query, top_k, doc_type, equipment_type
    ) -> list[dict[str, Any]]:
        query_eq = self._equipment_of(query)
        scored = []
        for doc in self._sim_docs:
            if doc_type and doc.get("doc_type") != doc_type:
                continue
            eq = doc.get("equipment_id")
            if query_eq and eq and eq != query_eq:
                continue
            if equipment_type:
                et = self._equipment_type(eq)
                if et is not None and et != equipment_type:
                    continue
            score = self._sim_score(query, doc)
            if score > 0:
                scored.append((score, doc))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            {
                "doc_id": doc.get("doc_id", ""),
                "page": doc.get("page"),
                "equipment_id": doc.get("equipment_id"),
                "doc_type": doc.get("doc_type"),
                "section": doc.get("section", ""),
                "content": doc.get("content", ""),
                "score": score,
                "is_simulated": True,
            }
            for score, doc in scored[:top_k]
        ]


# --------------------------------------------------------------------------- #
# 进程内单例：复用同一 httpx.Client，避免每次调用 RagClient() 都新建且
# 永不关闭的连接池；进程退出时统一 close。
# --------------------------------------------------------------------------- #
_instance: RagClient | None = None
_instance_lock = threading.Lock()


def get_rag_client(settings: Settings | None = None) -> RagClient:
    """返回进程内共享的 RagClient 单例（复用同一底层 HTTP 客户端）。"""
    global _instance
    settings = settings or get_settings()
    with _instance_lock:
        if _instance is None:
            _instance = RagClient(settings=settings)
            atexit.register(_instance.close)
        return _instance


def reset_rag_client() -> None:
    """关闭并清空单例（测试 / 运行时切换 RAG 后端时使用）。"""
    global _instance
    with _instance_lock:
        if _instance is not None:
            try:
                _instance.close()
            except Exception as exc:  # noqa: BLE001
                logger.warning("重置 RAG 客户端失败：%s", exc)
        _instance = None
