"""FastAPI 入口：文档上传、索引构建与 RAG 问答三个核心接口。"""

from __future__ import annotations

import logging
import re
from contextlib import asynccontextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from fastapi import Body, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import Settings, get_settings
from .schemas import (
    DocumentIndexResult,
    HealthResponse,
    IndexRequest,
    IndexResponse,
    QueryRequest,
    QueryResponse,
    RetrieveRequest,
    RetrieveResponse,
    UploadResponse,
    UploadedDocument,
)
from .services import (
    EmbeddingClient,
    IndexingService,
    RagService,
    VectorStore,
    build_embedding_client,
    build_indexing_service,
    build_rag_service,
    build_retriever,
    build_vector_store,
)
from .services.document_loader import DocumentLoadError
from .services.embedding_client import EmbeddingError
from .services.rag_service import LLMError

logger = logging.getLogger(__name__)

_UPLOAD_CHUNK_SIZE = 1024 * 1024
_SAFE_FILENAME = re.compile(r"[^\w\u4e00-\u9fff.\- ]+")


@lru_cache
def get_embedding_client() -> EmbeddingClient:
    return build_embedding_client(get_settings())


@lru_cache
def get_vector_store() -> VectorStore:
    return build_vector_store(get_settings())


@lru_cache
def get_indexing_service() -> IndexingService:
    return build_indexing_service(
        get_settings(),
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )


@lru_cache
def get_rag_service() -> RagService:
    settings = get_settings()
    retriever = build_retriever(
        settings,
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )
    return build_rag_service(settings, retriever=retriever)


def _safe_filename(filename: str) -> str:
    name = Path(filename).name.strip()
    name = _SAFE_FILENAME.sub("_", name)
    if not name or name in {".", ".."}:
        raise HTTPException(status_code=400, detail="文件名不合法")
    return name


def _save_upload(upload: UploadFile, target: Path, max_bytes: int) -> int:
    size = 0
    try:
        with target.open("wb") as output:
            while chunk := upload.file.read(_UPLOAD_CHUNK_SIZE):
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"文件超过大小限制（{max_bytes // (1024 * 1024)} MB）",
                    )
                output.write(chunk)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    finally:
        upload.file.close()

    if size == 0:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"文件为空：{upload.filename}")
    return size


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_dirs()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    logger.info(
        "启动 %s v%s，raw=%s chroma=%s",
        settings.app_name,
        settings.app_version,
        settings.raw_path,
        settings.chroma_path,
    )
    yield
    logger.info("服务已停止")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="制造企业设备维修知识库 RAG 问答服务",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(ValueError)
    async def handle_value_error(request: Request, exc: ValueError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(DocumentLoadError)
    async def handle_document_error(request: Request, exc: DocumentLoadError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(EmbeddingError)
    async def handle_embedding_error(request: Request, exc: EmbeddingError):
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    @app.exception_handler(LLMError)
    async def handle_llm_error(request: Request, exc: LLMError):
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    def health(
        settings: Settings = Depends(get_settings),
        vector_store: VectorStore = Depends(get_vector_store),
    ) -> HealthResponse:
        return HealthResponse(
            status="ok",
            app=settings.app_name,
            version=settings.app_version,
            collection_count=vector_store.count(),
            embedding_model=settings.embedding_model,
            default_model=settings.llm_default_model,
        )

    @app.post(
        "/documents/upload",
        response_model=UploadResponse,
        status_code=201,
        tags=["documents"],
    )
    def upload_documents(
        files: list[UploadFile] = File(..., description="一个或多个 PDF 文件"),
        settings: Settings = Depends(get_settings),
    ) -> UploadResponse:
        if not files:
            raise HTTPException(status_code=400, detail="请至少上传一个 PDF 文件")

        settings.ensure_dirs()
        upload_dir = settings.raw_path / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        max_bytes = settings.max_upload_mb * 1024 * 1024

        stored: list[UploadedDocument] = []
        for upload in files:
            original = upload.filename or ""
            if Path(original).suffix.lower() != ".pdf":
                raise HTTPException(status_code=400, detail=f"仅支持 PDF 文件：{original}")
            header = upload.file.read(1024)
            upload.file.seek(0)
            if b"%PDF-" not in header:
                raise HTTPException(status_code=400, detail=f"不是有效的 PDF 文件：{original}")
            filename = _safe_filename(original)
            target = upload_dir / filename
            if target.exists():
                stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
                target = upload_dir / f"{target.stem}_{stamp}{target.suffix}"

            size = _save_upload(upload, target, max_bytes)
            stored.append(
                UploadedDocument(
                    document_id=target.stem,
                    filename=filename,
                    size_bytes=size,
                    stored_path=str(target),
                )
            )
            logger.info("已保存上传文件 %s（%d bytes）", target, size)

        return UploadResponse(documents=stored)

    @app.post(
        "/documents/index",
        response_model=IndexResponse,
        tags=["documents"],
    )
    def index_documents(
        payload: IndexRequest | None = Body(default=None),
        indexer: IndexingService = Depends(get_indexing_service),
    ) -> IndexResponse:
        request = payload or IndexRequest()
        summary = indexer.index_all(
            document_ids=request.document_ids,
            force=request.force,
            reset=request.reset,
        )
        return IndexResponse(
            documents=[DocumentIndexResult(**item.to_dict()) for item in summary.documents],
            document_count=summary.document_count,
            page_count=summary.page_count,
            chunk_count=summary.chunk_count,
            indexed_chunk_count=summary.indexed_chunk_count,
            skipped_documents=summary.skipped_documents,
            errors=summary.errors,
            reset=summary.reset,
            duration_ms=summary.duration_ms,
            collection_count=summary.collection_count,
        )

    @app.post("/rag/query", response_model=QueryResponse, tags=["rag"])
    def query_rag(
        payload: QueryRequest,
        rag_service: RagService = Depends(get_rag_service),
    ) -> QueryResponse:
        result = rag_service.answer(
            question=payload.question,
            top_k=payload.top_k,
            model_alias=payload.model,
            use_rewrite=payload.use_rewrite,
            use_rerank=payload.use_rerank,
        )
        return QueryResponse(**result.to_dict())

    @app.post("/rag/retrieve", response_model=RetrieveResponse, tags=["rag"])
    def retrieve_rag(
        payload: RetrieveRequest,
        rag_service: RagService = Depends(get_rag_service),
    ) -> RetrieveResponse:
        result = rag_service.retrieve(
            query=payload.query,
            top_k=payload.top_k,
            use_rewrite=payload.use_rewrite,
            use_rerank=payload.use_rerank,
        )
        return RetrieveResponse(**result.to_dict())

    return app


app = create_app()
