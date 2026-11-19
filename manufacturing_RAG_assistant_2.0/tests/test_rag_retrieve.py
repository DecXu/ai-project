"""仅检索端点 /rag/retrieve 测试：完整内容、不生成答案。"""

from fastapi.testclient import TestClient

from app import main
from app.config import Settings
from app.services.rag_service import RagRetrieval, RagService
from app.services.reranker import RerankHit, RerankResult
from app.services.retriever import RetrievedChunk


def make_chunk(chunk_id: str, page: int, document_id: str, content: str) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        content=content,
        metadata={"document_id": document_id, "source": f"{document_id}.pdf", "page": page},
        score=0.5,
        retrieval="hybrid",
        vector_score=0.8,
        bm25_score=1.2,
        rrf_score=0.03,
    )


class FakeRetriever:
    def __init__(self, chunks):
        self._chunks = chunks
        self.calls = []

    def retrieve(self, query, top_k=None, keywords=None):
        self.calls.append({"query": query, "top_k": top_k, "keywords": keywords})
        return list(self._chunks)


class FakeReranker:
    model = "qwen3-rerank"

    def __init__(self):
        self.calls = []

    def rerank(self, query, documents, top_n=None):
        self.calls.append({"query": query, "top_n": top_n})
        hits = [RerankHit(index=i, relevance_score=float(i)) for i in range(len(documents))]
        hits.sort(key=lambda hit: hit.relevance_score, reverse=True)
        return RerankResult(hits=hits, applied=True)


def _no_chat(messages, model_id):  # 若被调用说明实现错误
    raise AssertionError("retrieve 不应调用生成模型")


def test_retrieve_returns_full_content_without_generation(tmp_path):
    long_content = "V101 主轴驱动过载报警。" * 30  # 远超 160 字，用于验证不截断
    chunks = [
        make_chunk("c1", 1, "FC-001_故障代码说明", long_content),
        make_chunk("c2", 12, "MT-001_维修手册", "主轴驱动故障排除步骤 " * 20),
        make_chunk("c3", 3, "OP-001_操作手册", "开机检查与安全操作 " * 20),
    ]
    retriever = FakeRetriever(chunks)
    reranker = FakeReranker()
    service = RagService(
        settings=Settings(data_dir=tmp_path),
        retriever=retriever,
        chat_fn=_no_chat,
        reranker=reranker,
    )

    result = service.retrieve("VMC-01 V101 主轴 过载", top_k=3)

    assert isinstance(result, RagRetrieval)
    assert len(result.results) == 3
    # 重排生效：分数最高（原索引 2，OP-001）排在最前
    assert result.results[0]["doc_id"] == "OP-001"
    # 找到 FC-001，验证内容是完整原文、未被截断到 160 字
    fc001 = next(item for item in result.results if item["doc_id"] == "FC-001")
    assert len(fc001["content"]) == len(long_content.strip())
    assert not fc001["content"].endswith("…")
    # 重排分数与模式
    assert reranker.calls and reranker.calls[0]["top_n"] == 3
    assert result.results[0]["rerank_score"] is not None
    assert result.retrieval_mode == "hybrid"
    assert result.rerank["applied"] is True


def test_retrieve_disable_rerank(tmp_path):
    retriever = FakeRetriever([make_chunk("c1", 1, "FC-001_x", "内容" * 50)])
    reranker = FakeReranker()
    service = RagService(
        settings=Settings(data_dir=tmp_path),
        retriever=retriever,
        chat_fn=_no_chat,
        reranker=reranker,
    )

    result = service.retrieve("问题", top_k=1, use_rewrite=False, use_rerank=False)

    assert len(result.results) == 1
    assert reranker.calls == []
    assert result.rerank["applied"] is False


def test_retrieve_endpoint(monkeypatch):
    long_content = "完整证据片段 " * 40

    class FakeService:
        def retrieve(self, query, top_k=None, use_rewrite=None, use_rerank=None):
            return RagRetrieval(
                results=[
                    {
                        "id": 1,
                        "chunk_id": "FC-001_p1_c0",
                        "doc_id": "FC-001",
                        "document_id": "FC-001_故障代码说明",
                        "source": "FC-001.pdf",
                        "page": 1,
                        "score": 0.9,
                        "content": long_content,
                        "retrieval": "hybrid+rerank",
                        "rerank_score": 0.9,
                    }
                ],
                top_k=1,
                latency_ms=12,
                retrieval_mode="hybrid",
                rerank={"applied": True},
            )

    main.app.dependency_overrides[main.get_rag_service] = lambda: FakeService()
    try:
        with TestClient(main.app) as client:
            resp = client.post("/rag/retrieve", json={"query": "VMC-01 V101", "top_k": 1})
            assert resp.status_code == 200
            body = resp.json()
            assert body["results"][0]["doc_id"] == "FC-001"
            assert len(body["results"][0]["content"]) > 160  # 未截断
            assert body["retrieval_mode"] == "hybrid"

            bad = client.post("/rag/retrieve", json={"query": "   "})
            assert bad.status_code == 422
    finally:
        main.app.dependency_overrides.clear()
