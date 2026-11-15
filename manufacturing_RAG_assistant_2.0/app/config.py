"""全局配置：路径、模型、切块与检索参数统一从环境变量读取。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Manufacturing RAG Assistant"
    app_version: str = "2.0.0"
    log_level: str = "INFO"

    # ---- 文本模型（OpenAI 兼容接口） ----
    llm_api_key: str = ""
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_models: str = "flash:qwen3.8-flash,strong:qwen3.8-max"
    llm_default_model: str = "flash"
    llm_temperature: float = 0.3
    llm_timeout: float = 60.0
    llm_max_tokens: int = 1500

    # ---- 向量模型 ----
    dashscope_api_key: str = ""
    embedding_base_url: str = "https://ws-nie0by1p6t2lsamb.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
    embedding_model: str = "qwen3.7-text-embedding"
    embedding_batch_size: int = Field(default=10, ge=1, le=100)
    embedding_timeout: float = 60.0

    # ---- 文档处理 ----
    chunk_size: int = Field(default=600, ge=100)
    chunk_overlap: int = Field(default=100, ge=0)
    max_upload_mb: int = Field(default=50, ge=1)

    # ---- 检索 ----
    top_k: int = Field(default=5, ge=1)
    max_top_k: int = Field(default=20, ge=1)
    min_score: float = Field(default=0.0, ge=0.0, le=1.0)

    # ---- Query Rewrite（调用文本模型改写检索查询） ----
    enable_query_rewrite: bool = True
    query_rewrite_model: str = ""  # 空则使用 LLM_DEFAULT_MODEL
    query_rewrite_fail_open: bool = True  # 改写失败时回退到原始问题

    # ---- 混合检索（向量 + BM25，RRF 融合） ----
    enable_hybrid: bool = True
    vector_candidate_k: int = Field(default=20, ge=1)
    bm25_candidate_k: int = Field(default=20, ge=1)
    rrf_k: int = Field(default=60, ge=1)

    # ---- Reranker（qwen3-rerank 云端重排） ----
    enable_rerank: bool = True
    rerank_api_key: str = ""  # 空则回退到 DASHSCOPE_API_KEY
    rerank_base_url: str = (
        "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"
    )
    rerank_model: str = "qwen3-rerank"
    rerank_timeout: float = 30.0
    rerank_fail_open: bool = True  # 重排失败时保留融合顺序

    # ---- 向量库 ----
    collection_name: str = "maintenance_knowledge"
    chroma_distance: str = "cosine"

    # ---- 路径 ----
    data_dir: Path = BASE_DIR / "data"
    raw_dir: Path | None = None
    processed_dir: Path | None = None
    chroma_dir: Path | None = None

    @field_validator("chunk_overlap")
    @classmethod
    def _overlap_must_be_smaller(cls, value: int, info) -> int:
        chunk_size = info.data.get("chunk_size")
        if chunk_size is not None and value >= chunk_size:
            raise ValueError("CHUNK_OVERLAP 必须小于 CHUNK_SIZE")
        return value

    @field_validator("llm_models")
    @classmethod
    def _validate_models(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("LLM_MODELS 不能为空，格式如 flash:qwen3.8-flash,strong:qwen3.8-max")
        if ":" not in value:
            raise ValueError("LLM_MODELS 需要 alias:model 格式")
        return value.strip()

    @property
    def raw_path(self) -> Path:
        return self.raw_dir or self.data_dir / "raw"

    @property
    def processed_path(self) -> Path:
        return self.processed_dir or self.data_dir / "processed"

    @property
    def chroma_path(self) -> Path:
        return self.chroma_dir or self.data_dir / "chroma"

    @property
    def model_map(self) -> dict[str, str]:
        """别名 -> 真实模型 ID。"""
        mapping: dict[str, str] = {}
        for item in self.llm_models.split(","):
            item = item.strip()
            if not item:
                continue
            alias, _, model_id = item.partition(":")
            mapping[alias.strip()] = model_id.strip()
        return mapping

    def resolve_model(self, alias: str | None = None) -> tuple[str, str]:
        """返回 (alias, model_id)，未指定时使用默认别名。"""
        mapping = self.model_map
        name = (alias or self.llm_default_model).strip()
        if name not in mapping:
            available = ", ".join(sorted(mapping))
            raise ValueError(f"未知的模型别名「{name}」，可选：{available}")
        return name, mapping[name]

    def resolve_query_rewrite_model(self) -> tuple[str, str]:
        """返回改写查询所用的 (alias, model_id)。"""
        return self.resolve_model(self.query_rewrite_model or None)

    @property
    def effective_rerank_api_key(self) -> str:
        return self.rerank_api_key or self.dashscope_api_key

    def ensure_dirs(self) -> None:
        for path in (self.raw_path, self.processed_path, self.chroma_path):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
