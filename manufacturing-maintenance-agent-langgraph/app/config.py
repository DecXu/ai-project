"""应用配置：集中管理模型、RAG、持久化与审批相关设置。"""

import json
import shlex
import sys
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class _CaseInsensitiveStrEnum(StrEnum):
    """大小写不敏感的字符串枚举基类。

    ``_missing_`` 会在直接匹配失败时把输入做 ``strip().lower()`` 再匹配一次，
    因此 ``TOOL_BACKEND=MCP``、``RAG_MODE= Http `` 这类写法也能被正确解析。
    """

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


class ToolBackend(_CaseInsensitiveStrEnum):
    """工具后端：项目内原生工具 / 独立 MCP 服务。"""

    native = "native"
    mcp = "mcp"


class McpTransport(_CaseInsensitiveStrEnum):
    """MCP 客户端传输方式。"""

    stdio = "stdio"
    http = "http"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "Manufacturing Maintenance Agent LangGraph"
    app_version: str = "1.0.0"
    log_level: str = "INFO"

    # ---- 模型 ----
    llm_api_key: str = ""
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_models: str = "flash:qwen3.8-flash,strong:qwen3.8-max"
    llm_default_model: str = "flash"
    llm_temperature: float = 0.2
    llm_timeout: float = 60.0
    llm_max_tokens: int = 1500
    agent_max_steps: int = Field(default=6, ge=1, le=20)

    # ---- RAG ----
    rag_mode: RagMode = RagMode.auto
    rag_base_url: str = "http://127.0.0.1:8000"
    rag_timeout: float = 30.0
    rag_retries: int = Field(default=1, ge=0, le=5)
    rag_search_candidate_k: int = Field(default=20, ge=1)
    rag_use_query_rewrite: bool = False

    # ---- 工具后端开关 ----
    # native：使用项目内置的原生 LangChain 工具（默认）
    # mcp   ：通过 MCP 客户端调用独立的 manufacturing-maintenance-mcp 服务
    tool_backend: ToolBackend = ToolBackend.native

    # ---- MCP 客户端（tool_backend=mcp 时生效）----
    mcp_transport: McpTransport = McpTransport.stdio  # stdio（本地子进程）/ http（streamable-http 网络服务）
    mcp_timeout: float = 30.0
    # stdio：拉起 MCP 服务的方式（command + 服务脚本路径 + 可选额外参数）
    mcp_command: str | None = None  # 默认使用当前解释器 sys.executable
    mcp_server_path: str | None = None  # 默认指向同级目录 manufacturing-maintenance-mcp/server.py
    mcp_server_cwd: str | None = None  # 默认使用服务脚本所在目录
    mcp_server_args: str = ""  # 额外参数（空格分隔），会追加到服务脚本路径之后
    # http：MCP 服务地址（--transport http 启动）
    mcp_server_url: str = "http://127.0.0.1:8765/mcp"
    # 透传给 MCP 子进程的额外环境变量（JSON 对象字符串，例如 {"RAG_MODE": "simulated"}）
    mcp_server_env: str = ""

    # ---- 数据目录 ----
    data_dir: Path = BASE_DIR / "data"
    equipment_registry_path: Path | None = None
    simulated_docs_path: Path | None = None

    # ---- 持久化 ----
    checkpoint_db_path: Path | None = None  # LangGraph Checkpointer（执行现场）
    business_db_path: Path | None = None  # 业务库：工单 / 审批 / 审计 / 任务

    # ---- 审批 ----
    approval_required: bool = True
    default_approver_role: str = "maintenance_approver"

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
    def resolved_checkpoint_db_path(self) -> Path:
        return self.checkpoint_db_path or self.data_dir / "checkpoints.db"

    @property
    def resolved_business_db_path(self) -> Path:
        return self.business_db_path or self.data_dir / "business.db"

    # ---- MCP 客户端解析 ----
    @property
    def use_mcp_backend(self) -> bool:
        return self.tool_backend == ToolBackend.mcp

    @property
    def resolved_mcp_command(self) -> str:
        return self.mcp_command or sys.executable

    @property
    def resolved_mcp_server_path(self) -> Path:
        if self.mcp_server_path:
            return Path(self.mcp_server_path).expanduser().resolve()
        return (BASE_DIR.parent / "manufacturing-maintenance-mcp" / "server.py").resolve()

    @property
    def resolved_mcp_server_cwd(self) -> Path:
        if self.mcp_server_cwd:
            return Path(self.mcp_server_cwd).expanduser().resolve()
        return self.resolved_mcp_server_path.parent

    @property
    def resolved_mcp_server_args(self) -> list[str]:
        args = [str(self.resolved_mcp_server_path)]
        extra = (self.mcp_server_args or "").strip()
        if extra:
            args.extend(shlex.split(extra))
        return args

    @property
    def mcp_server_env_map(self) -> dict[str, str]:
        raw = (self.mcp_server_env or "").strip()
        if not raw:
            return {}
        try:
            value = json.loads(raw)
        except ValueError:
            return {}
        if not isinstance(value, dict):
            return {}
        return {str(k): str(v) for k, v in value.items()}

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.resolved_checkpoint_db_path.parent.mkdir(parents=True, exist_ok=True)
        self.resolved_business_db_path.parent.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
