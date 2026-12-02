"""服务工厂：集中创建客户端，方便 FastAPI 依赖注入与脚本复用。"""

from __future__ import annotations

from ..config import Settings
from .chunker import TextChunker
from .document_loader import DocumentLoader
from .embedding_client import EmbeddingClient
from .rag_service import IndexingService, RagService
from .retriever import Retriever
from .vector_store import VectorStore

__all__ = [
    "EmbeddingClient",
    "IndexingService",
    "RagService",
    "Retriever",
    "TextChunker",
    "VectorStore",
    "build_embedding_client",
    "build_indexing_service",
    "build_rag_service",
    "build_retriever",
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
) -> Retriever:
    return Retriever(
        embedding_client=embedding_client or build_embedding_client(settings),
        vector_store=vector_store or build_vector_store(settings),
        default_top_k=settings.top_k,
        max_top_k=settings.max_top_k,
        min_score=settings.min_score,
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
    retriever: Retriever | None = None,
) -> RagService:
    return RagService(settings=settings, retriever=retriever or build_retriever(settings))
