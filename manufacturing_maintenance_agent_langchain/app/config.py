from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "Manufacturing Maintenance Agent LangChain"
    app_version: str = "1.0.0"
    log_level: str = "INFO"
    llm_api_key: str = ""
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_models: str = "flash:qwen3.8-flash,strong:qwen3.8-max"
    llm_default_model: str = "flash"
    llm_temperature: float = 0.2
    llm_timeout: float = 60.0
    llm_max_tokens: int = 1500
    agent_max_steps: int = Field(default=6, ge=1, le=20)
    rag_mode: str = "auto"
    rag_base_url: str = "http://127.0.0.1:8000"
    rag_timeout: float = 30.0
    rag_retries: int = Field(default=1, ge=0, le=5)
    rag_search_candidate_k: int = Field(default=20, ge=1)
    rag_use_query_rewrite: bool = False
    data_dir: Path = BASE_DIR / "data"
    equipment_registry_path: Path | None = None
    simulated_docs_path: Path | None = None
    session_db_path: Path | None = None

    @field_validator("rag_mode")
    @classmethod
    def validate_rag_mode(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"auto", "http", "real", "simulated"}:
            raise ValueError("RAG_MODE 只能是 auto / http / real / simulated")
        return value

    @property
    def model_map(self) -> dict[str, str]:
        return {
            alias.strip(): model.strip()
            for item in self.llm_models.split(",")
            for alias, _, model in [item.partition(":")]
            if alias.strip() and model.strip()
        }

    def resolve_model(self, alias: str | None = None) -> tuple[str, str]:
        name = (alias or self.llm_default_model).strip()
        if name not in self.model_map:
            raise ValueError(f"未知模型别名：{name}")
        return name, self.model_map[name]

    @property
    def resolved_equipment_registry_path(self) -> Path:
        return self.equipment_registry_path or self.data_dir / "equipment_registry.json"

    @property
    def resolved_simulated_docs_path(self) -> Path:
        return self.simulated_docs_path or self.data_dir / "simulated_docs.json"

    @property
    def resolved_session_db_path(self) -> Path:
        return self.session_db_path or self.data_dir / "sessions.db"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.resolved_session_db_path.parent.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
