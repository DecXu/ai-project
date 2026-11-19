"""全局配置：模型、RAG 集成、存储与路径统一从 .env 读取。"""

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

    app_name: str = "Manufacturing Maintenance Agent"
    app_version: str = "1.0.0"
    log_level: str = "INFO"

    # ---- 文本模型（OpenAI 兼容接口） ----
    llm_api_key: str = ""
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_models: str = "flash:qwen3.8-flash,strong:qwen3.8-max"
    llm_default_model: str = "flash"
    llm_temperature: float = 0.2
    llm_timeout: float = 60.0
    llm_max_tokens: int = 1500

    # ---- Agent ----
    agent_max_steps: int = Field(default=6, ge=1, le=20)

    # ---- RAG 集成 ----
    # auto: http → 进程内 → 模拟；http: 只走 RAG 服务 HTTP；real: 只走进程内；simulated: 只用模拟
    rag_mode: str = "auto"
    rag_project_root: Path = BASE_DIR.parent / "manufacturing_RAG_assistant_2.0"
    rag_base_url: str = "http://127.0.0.1:8000"
    rag_timeout: float = 30.0
    rag_retries: int = Field(default=1, ge=0, le=5)
    rag_search_candidate_k: int = Field(default=20, ge=1)
    rag_use_query_rewrite: bool = False

    # ---- 数据与存储 ----
    data_dir: Path = BASE_DIR / "data"
    sqlite_path: Path | None = None
    equipment_registry_path: Path | None = None
    simulated_docs_path: Path | None = None

    @field_validator("rag_mode")
    @classmethod
    def _validate_rag_mode(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"auto", "real", "http", "simulated"}:
            raise ValueError("RAG_MODE 只能是 auto / real / http / simulated")
        return value

    @field_validator("llm_models")
    @classmethod
    def _validate_models(cls, value: str) -> str:
        value = value.strip()
        if not value or ":" not in value:
            raise ValueError(
                "LLM_MODELS 需为 alias:model 形式，例如 flash:qwen3.8-flash"
            )
        return value

    # ---- 派生路径 ----
    @property
    def model_map(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for item in self.llm_models.split(","):
            alias, _, model_id = item.strip().partition(":")
            if alias.strip() and model_id.strip():
                mapping[alias.strip()] = model_id.strip()
        return mapping

    def resolve_model(self, alias: str | None = None) -> tuple[str, str]:
        mapping = self.model_map
        name = (alias or self.llm_default_model).strip()
        if name not in mapping:
            available = ", ".join(sorted(mapping))
            raise ValueError(f"未知的模型别名「{name}」，可选：{available}")
        return name, mapping[name]

    @property
    def resolved_rag_project_root(self) -> Path:
        root = self.rag_project_root
        if not root.is_absolute():
            root = (BASE_DIR / root).resolve()
        return root

    @property
    def resolved_sqlite_path(self) -> Path:
        return self.sqlite_path or (self.data_dir / "agent.db")

    @property
    def resolved_equipment_registry_path(self) -> Path:
        return self.equipment_registry_path or (
            self.data_dir / "equipment_registry.json"
        )

    @property
    def resolved_simulated_docs_path(self) -> Path:
        return self.simulated_docs_path or (self.data_dir / "simulated_docs.json")

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.resolved_sqlite_path.parent.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
