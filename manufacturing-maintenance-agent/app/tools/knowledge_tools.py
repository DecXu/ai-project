"""知识库检索工具：按关键词/设备类型检索手册、SOP、故障说明等。

内部直接复用 RAG 2.0 的 Hybrid Search + Reranker，只返回原始证据片段，
不在工具内部生成答案。
"""

from typing import Any

from ..config import get_settings
from ..services.rag_client import RagClient


def search_maintenance_docs(
    query: str,
    equipment_type: str | None = None,
    doc_type: str | None = None,
    top_k: int = 5,
    rag_client: RagClient | None = None,
) -> dict[str, Any]:
    """检索维修相关资料，返回证据片段列表（含文档来源与页码）。"""
    client = rag_client or RagClient(get_settings())

    results = client.search(
        query,
        top_k=top_k,
        doc_type=doc_type,
        equipment_type=equipment_type,
    )

    return {
        "success": bool(results),
        "count": len(results),
        "results": results,
    }
