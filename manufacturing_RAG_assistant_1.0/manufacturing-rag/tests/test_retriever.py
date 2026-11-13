"""Top-K 检索与向量库行为测试（使用临时 Chroma，不访问网络）。"""

from app.services.retriever import Retriever
from app.services.vector_store import VectorStore


class FakeEmbeddingClient:
    def __init__(self, mapping: dict[str, list[float]]):
        self.mapping = mapping

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self.mapping[text] for text in texts]


def make_store(tmp_path, name: str = "retriever_test") -> VectorStore:
    store = VectorStore(tmp_path / "chroma", name)
    store.upsert(
        ids=["c1", "c2", "c3"],
        documents=["油位检查", "气压检查", "急停检查"],
        metadatas=[
            {"document_id": "doc-a", "source": "a.pdf", "page": 1, "chunk_index": 0},
            {"document_id": "doc-a", "source": "a.pdf", "page": 2, "chunk_index": 1},
            {"document_id": "doc-b", "source": "b.pdf", "page": 1, "chunk_index": 0},
        ],
        embeddings=[[1.0, 0.0, 0.0], [0.9, 0.1, 0.0], [0.0, 1.0, 0.0]],
    )
    return store


def make_retriever(store: VectorStore, **kwargs) -> Retriever:
    return Retriever(
        embedding_client=FakeEmbeddingClient({"油位": [1.0, 0.0, 0.0]}),
        vector_store=store,
        default_top_k=5,
        max_top_k=2,
        **kwargs,
    )


def test_retrieve_returns_sorted_top_k(tmp_path):
    retriever = make_retriever(make_store(tmp_path))

    chunks = retriever.retrieve("油位", top_k=10)

    assert len(chunks) == 2
    assert [chunk.chunk_id for chunk in chunks] == ["c1", "c2"]
    assert chunks[0].score >= chunks[1].score
    assert chunks[0].score == 1.0
    assert chunks[0].metadata["source"] == "a.pdf"
    assert chunks[0].metadata["page"] == 1


def test_min_score_filters_low_relevance(tmp_path):
    retriever = make_retriever(make_store(tmp_path), min_score=0.995)

    chunks = retriever.retrieve("油位")

    assert [chunk.chunk_id for chunk in chunks] == ["c1"]


def test_empty_store_returns_empty_list(tmp_path):
    store = VectorStore(tmp_path / "empty", "empty_collection")
    retriever = make_retriever(store)

    assert retriever.retrieve("油位") == []


def test_empty_query_rejected(tmp_path):
    retriever = make_retriever(make_store(tmp_path))

    try:
        retriever.retrieve("   ")
    except ValueError as exc:
        assert "不能为空" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("空问题应抛出 ValueError")


def test_vector_store_has_and_delete_document(tmp_path):
    store = make_store(tmp_path)

    assert store.has_document("doc-a") is True
    store.delete_document("doc-a")
    assert store.has_document("doc-a") is False
    assert store.count() == 1


def test_vector_store_reset(tmp_path):
    store = make_store(tmp_path)
    assert store.count() == 3

    store.reset()

    assert store.count() == 0
    assert store.has_document("doc-a") is False
