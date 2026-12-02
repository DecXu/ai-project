"""RAG 适配层。

把「manufacturing-RAG-assistant-2.0」的检索能力（Hybrid Search + Reranker）包装成
只返回「原始证据片段」的 Python 检索接口，**不在内部生成答案**。

后端（由 RAG_MODE 控制）：
- http      : 通过 HTTP 调用 RAG 服务的 POST /rag/retrieve（服务解耦，推荐）。
- real      : 进程内导入 RAG 项目，直接调用 HybridRetriever + RerankerClient。
- simulated : 只用本地模拟语料 data/simulated_docs.json（离线演示/测试）。
- auto      : 依次尝试 http → 进程内 → 模拟，任一层可用即返回。

两种真实后端最终都返回统一的证据结构：
    {doc_id, page, equipment_id, doc_type, section, content, score, is_simulated}
"""

import importlib
import importlib.util
import json
import logging
import re
import sys
import threading
from pathlib import Path
from typing import Any

from ..config import Settings

logger = logging.getLogger(__name__)

_DOC_TYPE_BY_PREFIX = {
    "OP": "manual",
    "MT": "repair",
    "FC": "fault_code",
    "SOP": "sop",
    "FAQ": "faq",
}

_ASCII_TOKEN = re.compile(r"[a-z0-9][a-z0-9\-]+")

# RAG_MODE -> 后端尝试顺序
_BACKEND_ORDER = {
    "http": ["http"],
    "real": ["inprocess"],
    "simulated": ["simulated"],
    "auto": ["http", "inprocess", "simulated"],
}


class RagClient:
    def __init__(self, settings: Settings, http_client: Any | None = None):
        self.settings = settings
        self.mode = settings.rag_mode
        self._lock = threading.Lock()
        self._retriever = None
        self._reranker = None
        self._http_client = http_client
        self._registry = self._load_registry()
        self._sim_docs = self._load_sim_docs()

    # ------------------------------------------------------------ 数据加载
    def _load_registry(self) -> dict[str, dict]:
        path = self.settings.resolved_equipment_registry_path
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("加载设备台账失败：%s", exc)
            return {}

    def _load_sim_docs(self) -> list[dict]:
        path = self.settings.resolved_simulated_docs_path
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("加载模拟语料失败：%s", exc)
            return []

    @property
    def equipment_ids(self) -> list[str]:
        return list(self._registry.keys())

    # ------------------------------------------------------------ 元数据解析
    @staticmethod
    def _doc_id_of(document_id: str, chunk_id: str = "") -> str:
        source = document_id or chunk_id or ""
        return source.split("_")[0] if source else ""

    @staticmethod
    def _doc_type_of(doc_id: str) -> str | None:
        prefix = (doc_id or "").split("-")[0].upper()
        return _DOC_TYPE_BY_PREFIX.get(prefix)

    def _equipment_of(self, text: str) -> str | None:
        haystack = text or ""
        for equipment_id in self._registry:
            if equipment_id in haystack:
                return equipment_id
        return None

    def _equipment_type(self, equipment_id: str | None) -> str | None:
        if not equipment_id:
            return None
        return (self._registry.get(equipment_id) or {}).get("type")

    # ------------------------------------------------------------ 检索入口
    def search(
        self,
        query: str,
        top_k: int = 5,
        doc_type: str | None = None,
        equipment_type: str | None = None,
    ) -> list[dict[str, Any]]:
        """返回证据片段列表（原始文本，不含生成答案）。"""
        top_k = max(1, min(int(top_k), 20))
        last_error: Exception | None = None

        for backend in _BACKEND_ORDER.get(self.mode, ["inprocess"]):
            try:
                results = self._run_backend(
                    backend, query, top_k, doc_type, equipment_type
                )
            except Exception as exc:  # 单个后端失败
                logger.warning("RAG 后端 %s 检索失败：%s", backend, exc)
                last_error = exc
                if self.mode != "auto":
                    raise
                continue
            if results:
                return results
            # 空结果：auto 继续尝试下一个后端；其它模式直接返回空
            if self.mode != "auto":
                return []

        if last_error and self.mode not in {"auto"}:
            raise last_error
        return []

    def _run_backend(
        self,
        backend: str,
        query: str,
        top_k: int,
        doc_type: str | None,
        equipment_type: str | None,
    ) -> list[dict[str, Any]]:
        if backend == "http":
            return self._search_http(query, top_k, doc_type, equipment_type)
        if backend == "simulated":
            return self._search_simulated(query, top_k, doc_type, equipment_type)
        return self._search_inprocess(query, top_k, doc_type, equipment_type)

    # ------------------------------------------------------------ HTTP 后端
    def _get_http_client(self) -> Any:
        if self._http_client is None:
            import httpx

            self._http_client = httpx.Client(timeout=self.settings.rag_timeout)
        return self._http_client

    def _post_retrieve(self, payload: dict) -> dict:
        client = self._get_http_client()
        url = self.settings.rag_base_url.rstrip("/") + "/rag/retrieve"
        attempts = self.settings.rag_retries + 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            try:
                response = client.post(url, json=payload)
                response.raise_for_status()
                return response.json()
            except Exception as exc:
                last_error = exc
                if attempt >= attempts - 1:
                    raise
        raise last_error if last_error else RuntimeError("RAG HTTP 调用失败")

    def _search_http(
        self, query: str, top_k: int, doc_type: str | None, equipment_type: str | None
    ) -> list[dict[str, Any]]:
        candidate_k = max(top_k, self.settings.rag_search_candidate_k)
        payload = {
            "query": query,
            "top_k": candidate_k,
            "use_rewrite": self.settings.rag_use_query_rewrite,
            "use_rerank": True,
        }
        data = self._post_retrieve(payload)
        return self._finalize_http(
            data.get("results", []) or [], query, top_k, doc_type, equipment_type
        )

    def _finalize_http(
        self,
        items: list[dict],
        query: str,
        top_k: int,
        doc_type: str | None,
        equipment_type: str | None,
    ) -> list[dict[str, Any]]:
        query_equipment = self._equipment_of(query)
        results: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            document_id = item.get("document_id", "") or ""
            doc_id = item.get("doc_id") or self._doc_id_of(
                document_id, item.get("chunk_id", "")
            )
            item_doc_type = item.get("doc_type") or self._doc_type_of(doc_id)
            if doc_type and item_doc_type != doc_type:
                continue

            equipment_id = item.get("equipment_id") or self._equipment_of(
                f"{document_id} {item.get('source', '')}"
            )
            if query_equipment and equipment_id and equipment_id != query_equipment:
                continue
            if equipment_type:
                item_equip_type = self._equipment_type(equipment_id)
                if item_equip_type is not None and item_equip_type != equipment_type:
                    continue

            rerank_score = item.get("rerank_score")
            score = rerank_score if rerank_score is not None else item.get("score")
            results.append(
                {
                    "doc_id": doc_id,
                    "page": item.get("page"),
                    "equipment_id": equipment_id,
                    "doc_type": item_doc_type,
                    "section": item.get("section", "") or "",
                    "content": item.get("content", ""),
                    "score": round(float(score), 4) if score is not None else None,
                    "is_simulated": False,
                }
            )
            if len(results) >= top_k:
                break
        return results

    # ------------------------------------------------------------ 进程内后端
    def _ensure_rag(self) -> None:
        if self._retriever is not None:
            return
        with self._lock:
            if self._retriever is not None:
                return

            rag_root = self.settings.resolved_rag_project_root
            pkg_dir = rag_root / "app"
            if not pkg_dir.exists():
                raise RuntimeError(f"未找到 RAG 项目：{rag_root}")

            alias = "manufacturing_rag"
            if alias not in sys.modules:
                spec = importlib.util.spec_from_file_location(
                    alias,
                    pkg_dir / "__init__.py",
                    submodule_search_locations=[str(pkg_dir)],
                )
                if spec is None or spec.loader is None:
                    raise RuntimeError("无法加载 RAG 包")
                module = importlib.util.module_from_spec(spec)
                sys.modules[alias] = module
                spec.loader.exec_module(module)

            services = importlib.import_module(f"{alias}.services")
            rag_config = importlib.import_module(f"{alias}.config")

            rag_settings = rag_config.get_settings()
            store = services.build_vector_store(rag_settings)
            if store.count() == 0:
                raise RuntimeError("RAG 向量库为空，请先在 RAG 项目执行入库")

            embedding = services.build_embedding_client(rag_settings)
            retriever = services.build_retriever(
                rag_settings, embedding_client=embedding, vector_store=store
            )
            reranker = services.RerankerClient(
                api_key=rag_settings.effective_rerank_api_key,
                base_url=rag_settings.rerank_base_url,
                model=rag_settings.rerank_model,
                timeout=rag_settings.rerank_timeout,
                fail_open=True,
            )
            self._retriever = retriever
            self._reranker = reranker
            logger.info("进程内 RAG 检索器已就绪（Hybrid + Reranker）")

    def _search_inprocess(
        self, query: str, top_k: int, doc_type: str | None, equipment_type: str | None
    ) -> list[dict[str, Any]]:
        self._ensure_rag()
        candidate_k = max(top_k, self.settings.rag_search_candidate_k)

        chunks = self._retriever.retrieve(query, candidate_k)

        if chunks and self._reranker is not None:
            documents = [chunk.content for chunk in chunks]
            rerank = self._reranker.rerank(
                query, documents, top_n=min(candidate_k, len(documents))
            )
            if rerank.applied and rerank.hits:
                reordered = []
                for hit in rerank.hits:
                    chunk = chunks[hit.index]
                    chunk.rerank_score = round(hit.relevance_score, 4)
                    reordered.append(chunk)
                chunks = reordered

        query_equipment = self._equipment_of(query)
        results: list[dict[str, Any]] = []
        for chunk in chunks:
            metadata = chunk.metadata or {}
            doc_id = self._doc_id_of(
                metadata.get("document_id", ""), getattr(chunk, "chunk_id", "")
            )
            chunk_doc_type = self._doc_type_of(doc_id)
            if doc_type and chunk_doc_type != doc_type:
                continue

            equipment_id = self._equipment_of(
                f"{metadata.get('document_id', '')} {metadata.get('source', '')}"
            )
            if query_equipment and equipment_id and equipment_id != query_equipment:
                continue
            if equipment_type:
                chunk_type = self._equipment_type(equipment_id)
                if chunk_type is not None and chunk_type != equipment_type:
                    continue

            rerank_score = getattr(chunk, "rerank_score", None)
            score = rerank_score if rerank_score is not None else chunk.score
            results.append(
                {
                    "doc_id": doc_id,
                    "page": metadata.get("page"),
                    "equipment_id": equipment_id,
                    "doc_type": chunk_doc_type,
                    "section": metadata.get("section", "") or "",
                    "content": chunk.content,
                    "score": round(float(score), 4),
                    "is_simulated": False,
                }
            )
            if len(results) >= top_k:
                break
        return results

    # ------------------------------------------------------------ 模拟后端
    def _sim_score(self, query: str, doc: dict[str, Any]) -> float:
        lowered = (query or "").lower()
        if not lowered.strip():
            return 0.0

        keywords = [str(k).lower() for k in doc.get("keywords", []) if str(k).strip()]
        matched = sum(1 for keyword in keywords if keyword in lowered)

        equipment_id = doc.get("equipment_id")
        if equipment_id and equipment_id.lower() in lowered:
            matched += 1

        content = (doc.get("content", "") or "").lower()
        token_hits = sum(
            1 for token in set(_ASCII_TOKEN.findall(lowered)) if token in content
        )

        if matched == 0 and token_hits == 0:
            return 0.0
        raw = matched + 0.5 * token_hits
        score = raw / (len(keywords) + 2)
        return min(round(score, 4), 0.99)

    def _search_simulated(
        self, query: str, top_k: int, doc_type: str | None, equipment_type: str | None
    ) -> list[dict[str, Any]]:
        query_equipment = self._equipment_of(query)
        scored: list[tuple[float, dict[str, Any]]] = []

        for doc in self._sim_docs:
            if doc_type and doc.get("doc_type") != doc_type:
                continue

            doc_equipment = doc.get("equipment_id")
            if query_equipment and doc_equipment and doc_equipment != query_equipment:
                continue
            if equipment_type:
                doc_equip_type = self._equipment_type(doc_equipment)
                if doc_equip_type is not None and doc_equip_type != equipment_type:
                    continue

            score = self._sim_score(query, doc)
            if score <= 0:
                continue
            scored.append((score, doc))

        scored.sort(key=lambda item: item[0], reverse=True)

        results: list[dict[str, Any]] = []
        for score, doc in scored[:top_k]:
            results.append(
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
            )
        return results
