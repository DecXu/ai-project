"""MCP 服务配置：数据目录与 RAG 检索后端。

该服务独立于业务 Agent 项目运行，自带设备台账与模拟语料，也可通过
``RAG_MODE=http`` 连接外部 RAG 服务。所有配置均可用环境变量 / ``.env`` 覆盖。
"""

from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent


class _CaseInsensitiveStrEnum(StrEnum):
    """大小写不敏感的字符串枚举基类（与业务项目配置保持一致的风格）。"""

    @classmethod
    def _missing_(cls, value: object):
        if isinstance(value, str):
            normalized = value.strip().lower()
            for member in cls:
                if member.value == normalized:
                    return member
        return None


class RagMode(_CaseInsensitiveStrEnum):
    """RAG 检索后端。"""

    auto = "auto"
    http = "http"
    simulated = "simulated"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    server_name: str = "manufacturing-maintenance-mcp"
    server_version: str = "1.0.0"
    log_level: str = "INFO"

    # ---- 数据目录 ----
    data_dir: Path = BASE_DIR / "data"
    equipment_registry_path: Path | None = None
    simulated_docs_path: Path | None = None

    # ---- RAG ----
    rag_mode: RagMode = RagMode.auto
    rag_base_url: str = "http://127.0.0.1:8000"
    rag_timeout: float = 30.0
    rag_search_candidate_k: int = Field(default=20, ge=1)
    rag_use_query_rewrite: bool = False

    # ---- HTTP 传输 ----
    host: str = "127.0.0.1"
    port: int = 8765

    @property
    def resolved_equipment_registry_path(self) -> Path:
        return self.equipment_registry_path or self.data_dir / "equipment_registry.json"

    @property
    def resolved_simulated_docs_path(self) -> Path:
        return self.simulated_docs_path or self.data_dir / "simulated_docs.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
