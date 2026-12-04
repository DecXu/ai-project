"""RAG 适配层。

把检索能力包装成只返回「原始证据片段」的 Python 检索接口，**不在内部生成答案**。

数据来源：本地模拟语料 data/simulated_docs.json（离线演示/测试）。

返回统一的证据结构：
    {doc_id, page, equipment_id, doc_type, section, content, score, is_simulated}
"""

import json
import logging
import re
from pathlib import Path
from typing import Any

from ..config import Settings

logger = logging.getLogger(__name__)

_ASCII_TOKEN = re.compile(r"[a-z0-9][a-z0-9\-]+")


class RagClient:
    def __init__(self, settings: Settings):
        self.settings = settings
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
        return self._search_simulated(query, top_k, doc_type, equipment_type)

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
