"""混合检索与 RRF 融合测试（不访问网络）。"""

from app.services.hybrid_retriever import HybridRetriever
from app.services.retriever import RetrievedChunk
from app.services.rrf import reciprocal_rank_fusion


def make_docs() -> list[dict]:
    return [
        {"chunk_id": "c1", "content": "主轴报警时先检查主轴油位与气压", "metadata": {"document_id": "d1"}},
        {"chunk_id": "c2", "content": "空压机排气温度高需要检查冷却水", "metadata": {"document_id": "d2"}},
        {"chunk_id": "c3", "content": "急停开关复位前需确认无人员危险", "metadata": {"document_id": "d3"}},
    ]


class FakeStore:
    def __init__(self, docs):
        self._docs = docs

    def count(self):
        return len(self._docs)

    def get_all(self):
        return list(self._docs)


class FakeVectorRetriever:
    def __init__(self, chunk_ids):
        self.chunk_ids = chunk_ids
        self.calls = []

    def retrieve(self, query, top_k=None, keywords=None):
        self.calls.append({"query": query, "top_k": top_k, "keywords": keywords})
        docs = {doc["chunk_id"]: doc for doc in make_docs()}
        return [
            RetrievedChunk(
                chunk_id=cid,
                content=docs[cid]["content"],
                metadata=docs[cid]["metadata"],
                score=0.9 - index * 0.1,
                vector_score=0.9 - index * 0.1,
            )
            for index, cid in enumerate(self.chunk_ids)
        ]


def test_rrf_fusion_ranks_and_scores():
    list_a = [{"chunk_id": "c1"}, {"chunk_id": "c2"}]
    list_b = [{"chunk_id": "c2"}, {"chunk_id": "c3"}]

    fused = reciprocal_rank_fusion([list_a, list_b], k=60, top_n=3)

    # c2 出现在两个列表里，融合分数应最高
    assert fused[0]["chunk_id"] == "c2"
    assert fused[0]["rrf_score"] > fused[1]["rrf_score"]


def test_hybrid_retriever_fuses_vector_and_bm25():
    docs = make_docs()
    vector_retriever = FakeVectorRetriever(chunk_ids=["c1", "c2"])
    retriever = HybridRetriever(
        vector_retriever=vector_retriever,
        vector_store=FakeStore(docs),
        vector_candidate_k=2,
        bm25_candidate_k=3,
        rrf_k=60,
        default_top_k=3,
        max_top_k=5,
    )

    chunks = retriever.retrieve("排气温度高", top_k=3, keywords=["空压机"])

    assert chunks
    assert all(chunk.retrieval == "hybrid" for chunk in chunks)
    # 向量召回了 c1/c2，BM25 关键词「排气温度高」命中了 c2
    top_ids = [chunk.chunk_id for chunk in chunks]
    assert "c2" in top_ids
    c2 = next(chunk for chunk in chunks if chunk.chunk_id == "c2")
    assert c2.vector_score is not None
    assert c2.bm25_score is not None
    assert c2.rrf_score is not None
    assert vector_retriever.calls[0]["keywords"] is None


def test_hybrid_retriever_forwards_rewritten_query():
    vector_retriever = FakeVectorRetriever(chunk_ids=["c1"])
    retriever = HybridRetriever(
        vector_retriever=vector_retriever,
        vector_store=FakeStore(make_docs()),
    )

    retriever.retrieve("主轴报警处理", top_k=2)

    assert vector_retriever.calls[0]["query"] == "主轴报警处理"
