from typing import Any

from langchain.tools import tool

from ..schemas.tools import SearchArgs
from ..services.rag_client import get_rag_client


@tool(args_schema=SearchArgs)
def search_maintenance_docs(
    query: str,
    equipment_type: str | None = None,
    doc_type: str | None = None,
    top_k: int = 5,
) -> dict[str, Any]:
    """检索维修手册、操作手册、SOP、故障代码和 FAQ，返回含来源页码的原始证据。"""
    results = get_rag_client().search(query, top_k, doc_type, equipment_type)
    return {"success": bool(results), "count": len(results), "results": results}
