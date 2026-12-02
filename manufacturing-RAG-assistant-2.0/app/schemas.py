"""接口请求 / 响应模型。"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class UploadedDocument(BaseModel):
    document_id: str
    filename: str
    size_bytes: int
    stored_path: str


class UploadResponse(BaseModel):
    message: str = "上传成功"
    documents: list[UploadedDocument]


class IndexRequest(BaseModel):
    document_ids: list[str] | None = Field(
        default=None,
        description="只索引指定文档（文件名去扩展名）；不传则索引 data/raw 下全部 PDF",
    )
    force: bool = Field(default=False, description="已入库的文档是否重新解析并覆盖")
    reset: bool = Field(default=False, description="索引前清空向量库")


class DocumentIndexResult(BaseModel):
    document_id: str
    pages: int
    chunks: int
    indexed_chunks: int
    skipped: bool = False


class IndexResponse(BaseModel):
    documents: list[DocumentIndexResult]
    document_count: int
    page_count: int
    chunk_count: int
    indexed_chunk_count: int
    skipped_documents: list[str]
    errors: list[str] = []
    reset: bool
    duration_ms: int
    collection_count: int


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    model: str | None = Field(default=None, description="模型别名，默认取 LLM_DEFAULT_MODEL")
    use_rewrite: bool | None = Field(default=None, description="是否使用 Query Rewrite；默认跟随 ENABLE_QUERY_REWRITE")
    use_rerank: bool | None = Field(default=None, description="是否使用 qwen3-rerank；默认跟随 ENABLE_RERANK")

    @field_validator("question")
    @classmethod
    def _strip_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("问题不能为空")
        return value


class SourceItem(BaseModel):
    id: int
    chunk_id: str
    document_id: str
    source: str
    page: int | None = None
    score: float
    snippet: str
    retrieval: str = "vector"
    vector_score: float | None = None
    bm25_score: float | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None


class TokenUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class QueryResponse(BaseModel):
    answer: str
    sources: list[SourceItem]
    model_alias: str
    model: str
    top_k: int
    latency_ms: int
    usage: TokenUsage
    rewritten_query: str = ""
    query_rewrite: dict = Field(default_factory=dict)
    retrieval_mode: str = "vector"
    rerank: dict = Field(default_factory=dict)


class RetrieveRequest(BaseModel):
    """仅检索请求：只做 召回 + 重排，不生成答案。"""

    query: str = Field(min_length=1, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    use_rewrite: bool | None = Field(
        default=None, description="是否使用 Query Rewrite；默认跟随 ENABLE_QUERY_REWRITE"
    )
    use_rerank: bool | None = Field(
        default=None, description="是否使用 qwen3-rerank；默认跟随 ENABLE_RERANK"
    )

    @field_validator("query")
    @classmethod
    def _strip_query(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("查询不能为空")
        return value


class RetrieveItem(BaseModel):
    """一条完整证据片段（不截断）。"""

    id: int
    chunk_id: str = ""
    doc_id: str
    document_id: str = ""
    source: str = ""
    page: int | None = None
    score: float
    content: str
    retrieval: str = "vector"
    vector_score: float | None = None
    bm25_score: float | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None


class RetrieveResponse(BaseModel):
    results: list[RetrieveItem]
    top_k: int
    latency_ms: int
    rewritten_query: str = ""
    query_rewrite: dict = Field(default_factory=dict)
    retrieval_mode: str = "vector"
    rerank: dict = Field(default_factory=dict)


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    collection_count: int
    embedding_model: str
    default_model: str
