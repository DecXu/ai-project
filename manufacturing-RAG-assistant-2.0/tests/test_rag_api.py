"""RAG 接口与问答编排测试（依赖全部使用离线假实现）。"""

from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import Settings
from app.prompts import NO_CONTEXT_ANSWER
from app.services.chunker import TextChunker
from app.services.document_loader import DocumentLoader
from app.services.rag_service import (
    DocumentIndexResult,
    IndexSummary,
    IndexingService,
    LLMError,
    RagAnswer,
    RagService,
)
from app.services.query_rewriter import RewriteResult
from app.services.reranker import RerankHit, RerankResult
from app.services.retriever import RetrievedChunk
from app.services.vector_store import VectorStore


class FakeIndexer:
    def __init__(self):
        self.calls = []

    def index_all(self, document_ids=None, force=False, reset=False):
        self.calls.append({"document_ids": document_ids, "force": force, "reset": reset})
        return IndexSummary(
            documents=[DocumentIndexResult("manual", pages=2, chunks=5, indexed_chunks=5)],
            skipped_documents=[],
            errors=[],
            reset=reset,
            duration_ms=12,
            collection_count=5,
        )


class FakeRagService:
    def __init__(self):
        self.calls = []

    def answer(self, question, top_k=None, model_alias=None, use_rewrite=None, use_rerank=None):
        self.calls.append(
            {
                "question": question,
                "top_k": top_k,
                "model_alias": model_alias,
                "use_rewrite": use_rewrite,
                "use_rerank": use_rerank,
            }
        )
        return RagAnswer(
            answer="根据资料 [1]，先检查油位。",
            sources=[
                {
                    "id": 1,
                    "chunk_id": "manual_p1_c0",
                    "document_id": "manual",
                    "source": "manual.pdf",
                    "page": 1,
                    "score": 0.9,
                    "snippet": "检查油位",
                }
            ],
            model_alias=model_alias or "flash",
            model="qwen3.8-flash",
            top_k=top_k or 5,
            latency_ms=100,
            usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        )


@pytest.fixture
def client(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path / "data")
    settings.ensure_dirs()
    original_get_settings = main.get_settings
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    main.app.dependency_overrides[original_get_settings] = lambda: settings
    with TestClient(main.app) as test_client:
        yield test_client, settings
    main.app.dependency_overrides.clear()


def test_upload_pdf(client):
    test_client, settings = client

    response = test_client.post(
        "/documents/upload",
        files={"files": ("manual.pdf", b"%PDF-1.4 test content", "application/pdf")},
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["documents"][0]["document_id"] == "manual"
    assert payload["documents"][0]["size_bytes"] == len(b"%PDF-1.4 test content")
    stored = settings.raw_path / "uploads" / "manual.pdf"
    assert stored.exists()
    assert stored.read_bytes() == b"%PDF-1.4 test content"


def test_upload_rejects_non_pdf(client):
    test_client, _ = client

    response = test_client.post(
        "/documents/upload",
        files={"files": ("note.txt", b"hello", "text/plain")},
    )

    assert response.status_code == 400
    assert "PDF" in response.json()["detail"]


def test_upload_rejects_empty_file(client):
    test_client, _ = client

    response = test_client.post(
        "/documents/upload",
        files={"files": ("empty.pdf", b"", "application/pdf")},
    )

    assert response.status_code == 400


def test_index_endpoint_uses_request_options(client):
    test_client, _ = client
    fake = FakeIndexer()
    main.app.dependency_overrides[main.get_indexing_service] = lambda: fake

    response = test_client.post(
        "/documents/index",
        json={"document_ids": ["manual"], "force": True, "reset": False},
    )

    assert response.status_code == 200
    payload = response.json()
    assert fake.calls == [{"document_ids": ["manual"], "force": True, "reset": False}]
    assert payload["document_count"] == 1
    assert payload["indexed_chunk_count"] == 5
    assert payload["collection_count"] == 5


def test_index_endpoint_accepts_empty_body(client):
    test_client, _ = client
    fake = FakeIndexer()
    main.app.dependency_overrides[main.get_indexing_service] = lambda: fake

    response = test_client.post("/documents/index")

    assert response.status_code == 200
    assert fake.calls[0] == {"document_ids": None, "force": False, "reset": False}


def test_query_endpoint_returns_sources(client):
    test_client, _ = client
    fake = FakeRagService()
    main.app.dependency_overrides[main.get_rag_service] = lambda: fake

    response = test_client.post(
        "/rag/query",
        json={"question": "主轴报警如何处理？", "top_k": 3, "model": "flash"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["answer"].startswith("根据资料")
    assert payload["sources"][0]["page"] == 1
    assert payload["model"] == "qwen3.8-flash"
    assert payload["usage"]["total_tokens"] == 15
    assert fake.calls == [
        {
            "question": "主轴报警如何处理？",
            "top_k": 3,
            "model_alias": "flash",
            "use_rewrite": None,
            "use_rerank": None,
        }
    ]


def test_query_validation(client):
    test_client, _ = client
    main.app.dependency_overrides[main.get_rag_service] = lambda: FakeRagService()

    assert test_client.post("/rag/query", json={"question": "   "}).status_code == 422
    assert test_client.post("/rag/query", json={"question": "x", "top_k": 0}).status_code == 422
    assert test_client.post("/rag/query", json={"question": "x", "top_k": 100}).status_code == 422


def test_query_maps_llm_error_to_502(client):
    test_client, _ = client

    class BrokenRag:
        def answer(self, question, top_k=None, model_alias=None, use_rewrite=None, use_rerank=None):
            raise LLMError("模型不可用")

    main.app.dependency_overrides[main.get_rag_service] = lambda: BrokenRag()

    response = test_client.post("/rag/query", json={"question": "问题"})

    assert response.status_code == 502
    assert response.json()["detail"] == "模型不可用"


def make_chunk() -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id="manual_p1_c0",
        content="检查油位并确认无泄漏。",
        metadata={"document_id": "manual", "source": "manual.pdf", "page": 1},
        score=0.88,
        distance=0.12,
    )


def make_retriever(chunks):
    class FakeRetriever:
        def __init__(self):
            self.calls = []

        def retrieve(self, query, top_k=None, keywords=None):
            self.calls.append({"query": query, "top_k": top_k, "keywords": keywords})
            return chunks

    return FakeRetriever()


def test_rag_service_builds_prompt_and_sources(tmp_path):
    captured = {}

    def fake_chat(messages, model_id):
        captured["messages"] = messages
        captured["model_id"] = model_id
        return {
            "content": "先检查油位 [1]。",
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        }

    settings = Settings(data_dir=tmp_path)
    retriever = make_retriever([make_chunk()])
    service = RagService(settings=settings, retriever=retriever, chat_fn=fake_chat)

    result = service.answer("油位怎么检查？", top_k=3)

    system_prompt = captured["messages"][0]["content"]
    assert "参考资料" in system_prompt
    assert "检查油位并确认无泄漏。" in system_prompt
    assert captured["messages"][1]["content"] == "油位怎么检查？"
    assert captured["model_id"] == "qwen3.8-flash"
    assert retriever.calls == [{"query": "油位怎么检查？", "top_k": 3, "keywords": []}]
    assert result.answer == "先检查油位 [1]。"
    assert result.sources[0]["chunk_id"] == "manual_p1_c0"
    assert result.sources[0]["score"] == 0.88
    assert result.usage["total_tokens"] == 120


def test_rag_service_returns_fallback_without_context(tmp_path):
    calls = []

    def fake_chat(messages, model_id):
        calls.append(model_id)
        return {"content": "不应被调用", "usage": {}}

    service = RagService(
        settings=Settings(data_dir=tmp_path),
        retriever=make_retriever([]),
        chat_fn=fake_chat,
    )

    result = service.answer("不存在的问题")

    assert result.answer == NO_CONTEXT_ANSWER
    assert result.sources == []
    assert calls == []


def test_rag_service_rejects_unknown_model(tmp_path):
    service = RagService(
        settings=Settings(data_dir=tmp_path),
        retriever=make_retriever([make_chunk()]),
        chat_fn=lambda messages, model_id: {"content": "ok", "usage": {}},
    )

    with pytest.raises(ValueError):
        service.answer("问题", model_alias="unknown")


def test_indexing_service_end_to_end(tmp_path):
    import json

    import pymupdf

    from app.services.chunker import TextChunker
    from app.services.document_loader import DocumentLoader
    from app.services.rag_service import IndexingService
    from app.services.vector_store import VectorStore

    class FakeEmbedding:
        def embed_texts(self, texts):
            return [[1.0, 0.0, 0.0] for _ in texts]

    settings = Settings(data_dir=tmp_path / "data")
    settings.ensure_dirs()
    pdf_path = settings.raw_path / "manual.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "Check oil level before starting. " * 10,
        fontsize=10,
    )
    doc.save(pdf_path)
    doc.close()

    store = VectorStore(settings.chroma_path, "index_test")
    service = IndexingService(
        settings=settings,
        loader=DocumentLoader(settings.raw_path),
        chunker=TextChunker(80, 20),
        embedding_client=FakeEmbedding(),
        vector_store=store,
    )

    summary = service.index_all()

    assert summary.document_count == 1
    assert summary.page_count == 1
    assert summary.chunk_count >= 2
    assert summary.indexed_chunk_count == summary.chunk_count
    assert store.count() == summary.chunk_count

    processed = settings.processed_path / "manual.json"
    assert processed.exists()
    payload = json.loads(processed.read_text(encoding="utf-8"))
    assert payload["document_id"] == "manual"
    assert payload["chunks"][0]["metadata"]["page"] == 1

    again = service.index_all()
    assert again.skipped_documents == ["manual"]
    assert again.indexed_chunk_count == 0


def test_upload_rejects_invalid_pdf_header(client):
    test_client, _ = client

    response = test_client.post(
        "/documents/upload",
        files={"files": ("fake.pdf", b"this is not a pdf", "application/pdf")},
    )

    assert response.status_code == 400
    assert "有效的 PDF" in response.json()["detail"]


def test_force_reindex_removes_stale_chunks(tmp_path):
    class FakeEmbedding:
        def embed_texts(self, texts):
            return [[1.0, 0.0, 0.0] for _ in texts]

    settings = Settings(data_dir=tmp_path / "data")
    settings.ensure_dirs()
    pdf_path = settings.raw_path / "manual.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Check oil level before starting. " * 10, fontsize=10)
    doc.save(pdf_path)
    doc.close()

    store = VectorStore(settings.chroma_path, "force_test")
    service = IndexingService(
        settings=settings,
        loader=DocumentLoader(settings.raw_path),
        chunker=TextChunker(80, 20),
        embedding_client=FakeEmbedding(),
        vector_store=store,
    )

    first = service.index_all()
    assert first.chunk_count > 1
    assert store.count() == first.chunk_count

    service.chunker = TextChunker(2000, 0)
    second = service.index_all(force=True)

    assert second.indexed_chunk_count == 1
    assert store.count() == 1


class FakeRewriter:
    def rewrite(self, question):
        return RewriteResult(
            original_query=question,
            rewritten_query="VMC-01 主轴报警处理步骤",
            keywords=["主轴报警", "VMC-01"],
            used_model="qwen3.8-flash",
            applied=True,
        )


class FakeReranker:
    model = "qwen3-rerank"

    def __init__(self):
        self.calls = []

    def rerank(self, query, documents, top_n=None):
        self.calls.append({"query": query, "documents": documents, "top_n": top_n})
        # 让最后一个候选排到最前，验证重排确实生效
        hits = [
            RerankHit(index=index, relevance_score=float(index))
            for index in range(len(documents))
        ]
        hits.sort(key=lambda hit: hit.relevance_score, reverse=True)
        return RerankResult(hits=hits, applied=True)


def make_hybrid_chunk(chunk_id: str, page: int) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        content=f"片段内容 {chunk_id}",
        metadata={"document_id": "manual", "source": "manual.pdf", "page": page},
        score=0.5,
        retrieval="hybrid",
        vector_score=0.8,
        bm25_score=1.2,
        rrf_score=0.03,
    )


def test_rag_service_pipeline_rewrite_hybrid_rerank(tmp_path):
    captured = {}

    def fake_chat(messages, model_id):
        captured["messages"] = messages
        return {"content": "先检查主轴油位 [1]。", "usage": {"total_tokens": 42}}

    retriever = make_retriever(
        [
            make_hybrid_chunk("c1", 1),
            make_hybrid_chunk("c2", 2),
            make_hybrid_chunk("c3", 3),
        ]
    )
    reranker = FakeReranker()
    service = RagService(
        settings=Settings(data_dir=tmp_path),
        retriever=retriever,
        chat_fn=fake_chat,
        query_rewriter=FakeRewriter(),
        reranker=reranker,
    )

    result = service.answer("机器报警", top_k=2)

    # 改写后的查询被用于检索，关键词传给 BM25
    assert retriever.calls[0]["query"] == "VMC-01 主轴报警处理步骤"
    assert retriever.calls[0]["keywords"] == ["主轴报警", "VMC-01"]
    # 重排使用原始问题精排
    assert reranker.calls[0]["query"] == "机器报警"
    assert reranker.calls[0]["top_n"] == 2
    # 重排后取前 2：c3 分数最高，其次 c2
    assert [source["chunk_id"] for source in result.sources] == ["c3", "c2"]
    assert result.sources[0]["rerank_score"] is not None
    assert result.sources[0]["retrieval"] == "hybrid+rerank"
    assert result.retrieval_mode == "hybrid"
    assert result.rewritten_query == "VMC-01 主轴报警处理步骤"
    assert result.query_rewrite["keywords"] == ["主轴报警", "VMC-01"]
    assert result.rerank["applied"] is True


def test_rag_service_can_disable_rewrite_and_rerank(tmp_path):
    retriever = make_retriever([make_hybrid_chunk("c1", 1)])
    reranker = FakeReranker()
    service = RagService(
        settings=Settings(data_dir=tmp_path),
        retriever=retriever,
        chat_fn=lambda messages, model_id: {"content": "ok", "usage": {}},
        query_rewriter=FakeRewriter(),
        reranker=reranker,
    )

    result = service.answer("原问题", top_k=1, use_rewrite=False, use_rerank=False)

    assert retriever.calls[0]["query"] == "原问题"
    assert retriever.calls[0]["keywords"] == []
    assert reranker.calls == []
    assert result.rerank["applied"] is False
