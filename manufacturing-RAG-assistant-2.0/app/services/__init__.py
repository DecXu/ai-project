"""服务工厂：集中创建客户端，方便 FastAPI 依赖注入与脚本复用。"""

from __future__ import annotations

from ..config import Settings
from .bm25_retriever import BM25Retriever
from .chunker import TextChunker
from .document_loader import DocumentLoader
from .embedding_client import EmbeddingClient
from .hybrid_retriever import HybridRetriever
from .query_rewriter import QueryRewriter
from .rag_service import IndexingService, RagService
from .reranker import RerankerClient
from .retriever import Retriever
from .vector_store import VectorStore

__all__ = [
    "BM25Retriever", "EmbeddingClient", "HybridRetriever", "IndexingService",
    "QueryRewriter", "RagService", "RerankerClient", "Retriever",
    "TextChunker", "VectorStore", "build_embedding_client",
    "build_indexing_service", "build_rag_service", "build_retriever",
    "build_vector_store",
]


def build_embedding_client(settings: Settings) -> EmbeddingClient:
    return EmbeddingClient(
        api_key=settings.dashscope_api_key,
        base_url=settings.embedding_base_url,
        model=settings.embedding_model,
        batch_size=settings.embedding_batch_size,
        timeout=settings.embedding_timeout,
    )


def build_vector_store(settings: Settings) -> VectorStore:
    settings.ensure_dirs()
    return VectorStore(
        path=settings.chroma_path,
        collection_name=settings.collection_name,
        distance=settings.chroma_distance,
    )


def build_retriever(
    settings: Settings,
    embedding_client: EmbeddingClient | None = None,
    vector_store: VectorStore | None = None,
) -> Retriever | HybridRetriever:
    embedding = embedding_client or build_embedding_client(settings)
    store = vector_store or build_vector_store(settings)
    vector_retriever = Retriever(
        embedding_client=embedding,
        vector_store=store,
        default_top_k=settings.top_k,
        max_top_k=settings.max_top_k,
        min_score=settings.min_score,
    )
    if not settings.enable_hybrid:
        return vector_retriever
    return HybridRetriever(
        vector_retriever=vector_retriever,
        vector_store=store,
        vector_candidate_k=settings.vector_candidate_k,
        bm25_candidate_k=settings.bm25_candidate_k,
        rrf_k=settings.rrf_k,
        default_top_k=settings.top_k,
        max_top_k=settings.max_top_k,
    )


def build_indexing_service(
    settings: Settings,
    embedding_client: EmbeddingClient | None = None,
    vector_store: VectorStore | None = None,
) -> IndexingService:
    return IndexingService(
        settings=settings,
        loader=DocumentLoader(settings.raw_path),
        chunker=TextChunker(settings.chunk_size, settings.chunk_overlap),
        embedding_client=embedding_client or build_embedding_client(settings),
        vector_store=vector_store or build_vector_store(settings),
    )


def build_rag_service(
    settings: Settings,
    retriever: Retriever | HybridRetriever | None = None,
) -> RagService:
    rewrite_client = None
    if settings.enable_query_rewrite:
        _, model_id = settings.resolve_query_rewrite_model()
        rewrite_client = QueryRewriter(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=model_id,
            timeout=settings.llm_timeout,
            temperature=0.1,
            fail_open=settings.query_rewrite_fail_open,
        )

    reranker = None
    if settings.enable_rerank:
        reranker = RerankerClient(
            api_key=settings.effective_rerank_api_key,
            base_url=settings.rerank_base_url,
            model=settings.rerank_model,
            timeout=settings.rerank_timeout,
            fail_open=settings.rerank_fail_open,
        )
    return RagService(
        settings=settings,
        retriever=retriever or build_retriever(settings),
        query_rewriter=rewrite_client,
        reranker=reranker,
    )
