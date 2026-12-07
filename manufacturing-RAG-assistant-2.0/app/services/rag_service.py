"""索引与问答编排：把解析、清洗、切块、向量化、检索和生成串起来。"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from openai import OpenAI

from ..config import Settings
from ..prompts import NO_CONTEXT_ANSWER, build_context, build_messages
from .chunker import Chunk, TextChunker
from .document_cleaner import clean_pages
from .document_loader import DocumentLoadError, DocumentLoader, PageContent
from .embedding_client import EmbeddingClient, EmbeddingError
from .query_rewriter import QueryRewriter, RewriteResult
from .reranker import RerankerClient, RerankResult
from .retriever import RetrievedChunk, Retriever
from .vector_store import VectorStore

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """文本模型调用失败。"""


@dataclass
class DocumentIndexResult:
    document_id: str
    pages: int = 0
    chunks: int = 0
    indexed_chunks: int = 0
    skipped: bool = False

    def to_dict(self) -> dict:
        return {
            "document_id": self.document_id,
            "pages": self.pages,
            "chunks": self.chunks,
            "indexed_chunks": self.indexed_chunks,
            "skipped": self.skipped,
        }


@dataclass
class IndexSummary:
    documents: list[DocumentIndexResult] = field(default_factory=list)
    skipped_documents: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    reset: bool = False
    duration_ms: int = 0
    collection_count: int = 0

    @property
    def document_count(self) -> int:
        return len([item for item in self.documents if not item.skipped])

    @property
    def page_count(self) -> int:
        return sum(item.pages for item in self.documents)

    @property
    def chunk_count(self) -> int:
        return sum(item.chunks for item in self.documents)

    @property
    def indexed_chunk_count(self) -> int:
        return sum(item.indexed_chunks for item in self.documents)

    def to_dict(self) -> dict:
        return {
            "documents": [item.to_dict() for item in self.documents],
            "document_count": self.document_count,
            "page_count": self.page_count,
            "chunk_count": self.chunk_count,
            "indexed_chunk_count": self.indexed_chunk_count,
            "skipped_documents": self.skipped_documents,
            "errors": self.errors,
            "reset": self.reset,
            "duration_ms": self.duration_ms,
            "collection_count": self.collection_count,
        }


class IndexingService:
    """解析 PDF -> 清洗 -> 切块 -> Embedding -> 写入 Chroma。"""

    def __init__(
        self,
        settings: Settings,
        loader: DocumentLoader,
        chunker: TextChunker,
        embedding_client: EmbeddingClient,
        vector_store: VectorStore,
    ):
        self.settings = settings
        self.loader = loader
        self.chunker = chunker
        self.embedding_client = embedding_client
        self.vector_store = vector_store

    def index_all(
        self,
        document_ids: list[str] | None = None,
        force: bool = False,
        reset: bool = False,
    ) -> IndexSummary:
        started = time.perf_counter()
        if reset:
            self.vector_store.reset()

        paths = self.loader.list_documents()
        if document_ids:
            wanted = {item.strip() for item in document_ids if item.strip()}
            paths = [path for path in paths if path.stem in wanted]
            missing = wanted - {path.stem for path in paths}
            if missing:
                raise ValueError(f"未找到文档：{', '.join(sorted(missing))}")

        summary = IndexSummary(reset=reset)
        for path in paths:
            try:
                result = self.index_path(path, force=force)
            except DocumentLoadError as exc:
                logger.warning("文档解析失败 %s: %s", path.name, exc)
                summary.errors.append(str(exc))
                continue
            summary.documents.append(result)
            if result.skipped:
                summary.skipped_documents.append(result.document_id)

        summary.duration_ms = int((time.perf_counter() - started) * 1000)
        summary.collection_count = self.vector_store.count()
        logger.info("索引完成 %s", summary.to_dict())
        return summary

    def index_path(self, path: Path, force: bool = False) -> DocumentIndexResult:
        document_id = path.stem
        result = DocumentIndexResult(document_id=document_id)

        if not force and self.vector_store.has_document(document_id):
            result.skipped = True
            return result

        pages = self.loader.load_pdf(path)
        cleaned_pages = clean_pages(pages)
        if not cleaned_pages:
            raise DocumentLoadError(f"清洗后没有有效文本：{path.name}")

        chunks = self.chunker.split_pages(cleaned_pages)
        if not chunks:
            raise DocumentLoadError(f"切块后没有有效文本：{path.name}")

        self._write_processed(path, cleaned_pages, chunks)

        embeddings = self.embedding_client.embed_texts([chunk.content for chunk in chunks])
        # 先删除旧向量：force 重建时 chunk 数量可能变少，避免残留过期片段
        self.vector_store.delete_document(document_id)
        written = self.vector_store.upsert(
            ids=[chunk.chunk_id for chunk in chunks],
            documents=[chunk.content for chunk in chunks],
            metadatas=[chunk.to_metadata() for chunk in chunks],
            embeddings=embeddings,
        )

        result.pages = len(cleaned_pages)
        result.chunks = len(chunks)
        result.indexed_chunks = written
        return result

    def _write_processed(
        self,
        path: Path,
        pages: list[PageContent],
        chunks: list[Chunk],
    ) -> None:
        """把清洗后的页面与切块结果落盘，便于排查解析质量问题。"""
        target = self.settings.processed_path / f"{path.stem}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "document_id": path.stem,
            "source": path.name,
            "file_path": str(path),
            "pages": [
                {"page": page.page, "content": page.content} for page in pages
            ],
            "chunks": [
                {
                    "chunk_id": chunk.chunk_id,
                    "content": chunk.content,
                    "metadata": chunk.metadata,
                }
                for chunk in chunks
            ],
        }
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


ChatFn = Callable[[list[dict[str, str]], str], dict]


@dataclass
class RagAnswer:
    answer: str
    sources: list[dict]
    model_alias: str
    model: str
    top_k: int
    latency_ms: int
    usage: dict
    rewritten_query: str = ""
    query_rewrite: dict = field(default_factory=dict)
    retrieval_mode: str = "vector"
    rerank: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "answer": self.answer,
            "sources": self.sources,
            "model_alias": self.model_alias,
            "model": self.model,
            "top_k": self.top_k,
            "latency_ms": self.latency_ms,
            "usage": self.usage,
            "rewritten_query": self.rewritten_query,
            "query_rewrite": self.query_rewrite,
            "retrieval_mode": self.retrieval_mode,
            "rerank": self.rerank,
        }


@dataclass
class RagRetrieval:
    """仅检索结果：完整证据片段，不含生成答案。"""

    results: list[dict]
    top_k: int
    latency_ms: int
    rewritten_query: str = ""
    query_rewrite: dict = field(default_factory=dict)
    retrieval_mode: str = "vector"
    rerank: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "results": self.results,
            "top_k": self.top_k,
            "latency_ms": self.latency_ms,
            "rewritten_query": self.rewritten_query,
            "query_rewrite": self.query_rewrite,
            "retrieval_mode": self.retrieval_mode,
            "rerank": self.rerank,
        }


class RagService:
    """检索 Top-K 片段，拼接上下文后调用文本模型生成带来源的回答。"""

    def __init__(
        self,
        settings: Settings,
        retriever: Retriever,
        chat_fn: ChatFn | None = None,
        query_rewriter: QueryRewriter | None = None,
        reranker: RerankerClient | None = None,
    ):
        self.settings = settings
        self.retriever = retriever
        self.query_rewriter = query_rewriter
        self.reranker = reranker
        self._chat_fn = chat_fn or self._default_chat
        self._client: OpenAI | None = None

    @property
    def client(self) -> OpenAI:
        if self._client is None:
            self._client = OpenAI(
                api_key=self.settings.llm_api_key or "missing",
                base_url=self.settings.llm_base_url,
                timeout=self.settings.llm_timeout,
            )
        return self._client

    def _default_chat(self, messages: list[dict[str, str]], model_id: str) -> dict:
        if not self.settings.llm_api_key:
            raise LLMError("未配置 LLM_API_KEY，无法调用文本模型")
        try:
            response = self.client.chat.completions.create(
                model=model_id,
                messages=messages,
                temperature=self.settings.llm_temperature,
                max_tokens=self.settings.llm_max_tokens,
            )
        except Exception as exc:
            logger.exception("文本模型调用失败 model=%s", model_id)
            raise LLMError(f"调用模型失败：{exc}") from exc

        choices = getattr(response, "choices", None)
        if not choices:
            raise LLMError("模型没有返回任何结果")
        content = (choices[0].message.content or "").strip()
        if not content:
            raise LLMError("模型返回了空内容，请重试")

        raw_usage = getattr(response, "usage", None)
        usage = {
            "prompt_tokens": int(getattr(raw_usage, "prompt_tokens", 0) or 0),
            "completion_tokens": int(getattr(raw_usage, "completion_tokens", 0) or 0),
            "total_tokens": int(getattr(raw_usage, "total_tokens", 0) or 0),
        }
        return {"content": content, "usage": usage}

    def answer(
        self,
        question: str,
        top_k: int | None = None,
        model_alias: str | None = None,
        use_rewrite: bool | None = None,
        use_rerank: bool | None = None,
    ) -> RagAnswer:
        started = time.perf_counter()
        alias, model_id = self.settings.resolve_model(model_alias)
        effective_top_k = max(
            1, min(int(top_k or self.settings.top_k), self.settings.max_top_k)
        )
        rewrite_on = (
            self.settings.enable_query_rewrite if use_rewrite is None else use_rewrite
        ) and self.query_rewriter is not None
        rerank_on = (
            self.settings.enable_rerank if use_rerank is None else use_rerank
        ) and self.reranker is not None

        # 1) Query Rewrite：把口语问题改写成更利于检索的查询 + 关键词
        rewrite = RewriteResult(original_query=question, rewritten_query=question, applied=False)
        if rewrite_on:
            rewrite = self.query_rewriter.rewrite(question)
        search_query = rewrite.rewritten_query or question
        keywords = rewrite.keywords

        # 2) 混合检索：向量 + BM25 → RRF。重排时多召一些候选再精排
        candidate_k = (
            max(effective_top_k, self.settings.vector_candidate_k)
            if rerank_on
            else effective_top_k
        )
        try:
            chunks = self.retriever.retrieve(search_query, candidate_k, keywords=keywords)
        except EmbeddingError:
            raise

        # 3) Reranker：用原始问题对候选做精排，再截取 Top-K
        rerank_info = {"applied": False, "error": ""}
        if rerank_on and chunks:
            rerank_info = self._apply_rerank(question, chunks, effective_top_k)
        else:
            chunks = chunks[:effective_top_k]

        retrieval_mode = self._detect_mode(chunks)

        if not chunks:
            return RagAnswer(
                answer=NO_CONTEXT_ANSWER,
                sources=[],
                model_alias=alias,
                model=model_id,
                top_k=effective_top_k,
                latency_ms=int((time.perf_counter() - started) * 1000),
                usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                rewritten_query=search_query,
                query_rewrite=rewrite.to_dict(),
                retrieval_mode=retrieval_mode,
                rerank=rerank_info,
            )

        # 4) 生成：拼接上下文 + 调用文本模型
        context = build_context([chunk.to_dict() for chunk in chunks])
        messages = build_messages(context, question)
        result = self._chat_fn(messages, model_id)
        answer = (result.get("content") or "").strip()
        if not answer:
            raise LLMError("模型返回了空内容，请重试")

        sources = [
            self._build_source(index, chunk)
            for index, chunk in enumerate(chunks, start=1)
        ]
        return RagAnswer(
            answer=answer,
            sources=sources,
            model_alias=alias,
            model=model_id,
            top_k=effective_top_k,
            latency_ms=int((time.perf_counter() - started) * 1000),
            usage=result.get("usage")
            or {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            rewritten_query=search_query,
            query_rewrite=rewrite.to_dict(),
            retrieval_mode=retrieval_mode,
            rerank=rerank_info,
        )

    def retrieve(
        self,
        query: str,
        top_k: int | None = None,
        use_rewrite: bool | None = None,
        use_rerank: bool | None = None,
    ) -> RagRetrieval:
        """只做 Query Rewrite + 混合检索 + 重排，返回完整证据片段，不生成答案。"""
        started = time.perf_counter()
        effective_top_k = max(
            1, min(int(top_k or self.settings.top_k), self.settings.max_top_k)
        )
        rewrite_on = (
            self.settings.enable_query_rewrite if use_rewrite is None else use_rewrite
        ) and self.query_rewriter is not None
        rerank_on = (
            self.settings.enable_rerank if use_rerank is None else use_rerank
        ) and self.reranker is not None

        rewrite = RewriteResult(original_query=query, rewritten_query=query, applied=False)
        if rewrite_on:
            rewrite = self.query_rewriter.rewrite(query)
        search_query = rewrite.rewritten_query or query
        keywords = rewrite.keywords

        candidate_k = (
            max(effective_top_k, self.settings.vector_candidate_k)
            if rerank_on
            else effective_top_k
        )
        chunks = self.retriever.retrieve(search_query, candidate_k, keywords=keywords)

        rerank_info = {"applied": False, "error": ""}
        if rerank_on and chunks:
            rerank_info = self._apply_rerank(query, chunks, effective_top_k)
        else:
            chunks = chunks[:effective_top_k]

        retrieval_mode = self._detect_mode(chunks)
        results = [
            self._build_result(index, chunk)
            for index, chunk in enumerate(chunks, start=1)
        ]
        return RagRetrieval(
            results=results,
            top_k=effective_top_k,
            latency_ms=int((time.perf_counter() - started) * 1000),
            rewritten_query=search_query,
            query_rewrite=rewrite.to_dict(),
            retrieval_mode=retrieval_mode,
            rerank=rerank_info,
        )

    @staticmethod
    def _build_result(index: int, chunk: RetrievedChunk) -> dict:
        metadata = chunk.metadata or {}
        document_id = metadata.get("document_id", "")
        if document_id:
            doc_id = document_id.split("_")[0]
        elif chunk.chunk_id:
            doc_id = chunk.chunk_id.split("_")[0]
        else:
            doc_id = ""
        return {
            "id": index,
            "chunk_id": chunk.chunk_id,
            "doc_id": doc_id,
            "document_id": document_id,
            "source": metadata.get("source", ""),
            "page": metadata.get("page"),
            "equipment_id": metadata.get("equipment_id"),
            "score": chunk.score,
            "content": chunk.content.strip(),
            "retrieval": chunk.retrieval,
            "vector_score": chunk.vector_score,
            "bm25_score": chunk.bm25_score,
            "rrf_score": chunk.rrf_score,
            "rerank_score": chunk.rerank_score,
        }

    def _apply_rerank(
        self,
        question: str,
        chunks: list[RetrievedChunk],
        top_n: int,
    ) -> dict:
        """调用重排模型；失败时保留 RRF 顺序（fail-open）。"""
        documents = [chunk.content for chunk in chunks]
        result: RerankResult = self.reranker.rerank(question, documents, top_n=top_n)
        if result.applied and result.hits:
            reordered: list[RetrievedChunk] = []
            for hit in result.hits:
                chunk = chunks[hit.index]
                chunk.rerank_score = round(hit.relevance_score, 4)
                chunk.retrieval = f"{chunk.retrieval}+rerank"
                reordered.append(chunk)
            chunks[:] = reordered[:top_n]
            return {"applied": True, "error": "", "model": self.reranker.model}
        chunks[:] = chunks[:top_n]
        return {"applied": False, "error": result.error, "model": self.reranker.model}

    @staticmethod
    def _detect_mode(chunks: list[RetrievedChunk]) -> str:
        if not chunks:
            return "vector"
        modes = {chunk.retrieval.split("+")[0] for chunk in chunks}
        return "hybrid" if "hybrid" in modes else "vector"

    @staticmethod
    def _build_source(index: int, chunk: RetrievedChunk) -> dict:
        metadata = chunk.metadata or {}
        content = chunk.content.strip()
        snippet = content[:160] + ("…" if len(content) > 160 else "")
        return {
            "id": index,
            "chunk_id": chunk.chunk_id,
            "document_id": metadata.get("document_id", ""),
            "source": metadata.get("source", ""),
            "page": metadata.get("page"),
            "score": chunk.score,
            "snippet": snippet,
            "retrieval": chunk.retrieval,
            "vector_score": chunk.vector_score,
            "bm25_score": chunk.bm25_score,
            "rrf_score": chunk.rrf_score,
            "rerank_score": chunk.rerank_score,
        }
