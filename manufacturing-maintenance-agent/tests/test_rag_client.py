"""RAG 适配层测试（本地模拟语料，离线无网络）。"""

from app.config import Settings
from app.services.rag_client import RagClient


def test_search_returns_simulated_evidence():
    client = RagClient(Settings())

    results = client.search("VMC-01 V101 报警", top_k=5)

    assert results, "应检索到模拟语料"
    assert all(item["is_simulated"] is True for item in results)
    assert "FC-001" in {item["doc_id"] for item in results}


def test_search_filters_by_equipment():
    client = RagClient(Settings())

    results = client.search("VMC-01 V101 报警", top_k=5)

    # VMC-01 的结果不应混入其它设备
    assert all(
        item["equipment_id"] in (None, "VMC-01") for item in results
    )


def test_search_filters_by_doc_type():
    client = RagClient(Settings())

    results = client.search("VMC-01 V101", top_k=5, doc_type="fault_code")

    assert results
    assert all(item["doc_type"] == "fault_code" for item in results)


def test_search_empty_query_returns_nothing():
    client = RagClient(Settings())

    assert client.search("   ", top_k=5) == []
