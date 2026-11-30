"""配置加载：全部来自环境变量 / .env，模型单价来自 data/model_prices.json。

安全约定：api_key 只在构造 LLMClient 时使用，任何日志、异常信息、响应体都不得包含它。
模型单价不硬编码：来源为各服务商价格页，统一落盘到 data/model_prices.json，便于按需校准。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"
DEFAULT_PRICES_FILE = PROJECT_ROOT / "data" / "model_prices.json"

DEFAULT_TEMPERATURE = 0.0
DEFAULT_MAX_TOKENS = 2000
DEFAULT_TIMEOUT_SECONDS = 60.0
DEFAULT_MAX_RETRIES = 2
DEFAULT_RETRY_BACKOFF_SECONDS = 1.0
DEFAULT_MAX_INPUT_CHARS = 20000
DEFAULT_SESSION_MAX_TURNS = 10
DEFAULT_MAX_TOOL_ROUNDS = 5


class ConfigError(RuntimeError):
    """配置缺失或格式不合法。"""


class UnknownModelError(RuntimeError):
    """请求指定的模型不在允许列表中。"""


@dataclass(frozen=True)
class ModelPrice:
    """单个模型的单价，单位：配置货币 / 每 1M token。

    Attributes:
        model: 真实模型 ID。
        alias: 模型别名。
        input_per_1m: 输入 token 每 1M 价格。
        output_per_1m: 输出 token 每 1M 价格。
        currency: 计价货币，例如 CNY / USD。
        source: 单价来源页面 URL（服务商价格页）。
        fetched_at: 价格抓取日期，便于判断是否需要重新校准。
    """

    model: str
    alias: str
    input_per_1m: float
    output_per_1m: float
    currency: str
    source: str
    fetched_at: str


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str
    models: dict[str, str]  # 别名 -> 真实模型 ID
    default_model: str  # 别名
    prices: dict[str, ModelPrice] = field(default_factory=dict)  # 模型ID -> 单价
    temperature: float = DEFAULT_TEMPERATURE
    max_tokens: int = DEFAULT_MAX_TOKENS
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    max_retries: int = DEFAULT_MAX_RETRIES
    retry_backoff_seconds: float = DEFAULT_RETRY_BACKOFF_SECONDS
    max_input_chars: int = DEFAULT_MAX_INPUT_CHARS
    session_db_path: str = "data/sessions.db"
    session_max_turns: int = DEFAULT_SESSION_MAX_TURNS
    max_tool_rounds: int = DEFAULT_MAX_TOOL_ROUNDS
    log_level: str = "INFO"

    @property
    def max_attempts(self) -> int:
        return self.max_retries + 1

    def resolve_model(self, requested: str | None) -> tuple[str, str]:
        """把请求里的模型参数解析成 (别名, 模型ID)，限定在配置白名单内。"""
        key = (requested or self.default_model).strip()
        if key in self.models:
            return key, self.models[key]
        for alias, model_id in self.models.items():
            if model_id == key:
                return alias, model_id
        raise UnknownModelError(
            f"未知模型「{key}」，可用别名：{'、'.join(self.models)}"
        )

    def price_for(self, model_id: str) -> ModelPrice | None:
        return self.prices.get(model_id)

    def describe_models(self) -> list[dict[str, str | bool | float | None]]:
        result: list[dict[str, str | bool | float | None]] = []
        for alias, model_id in self.models.items():
            price = self.prices.get(model_id)
            result.append(
                {
                    "alias": alias,
                    "model": model_id,
                    "is_default": alias == self.default_model,
                    "input_per_1m": price.input_per_1m if price else None,
                    "output_per_1m": price.output_per_1m if price else None,
                    "currency": price.currency if price else None,
                }
            )
        return result


def _env_float(env: Mapping[str, str], key: str, default: float) -> float:
    raw = env.get(key, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        raise ConfigError(f"{key} 必须是数字，当前值：{raw}") from None


def _env_int(
    env: Mapping[str, str], key: str, default: int, *, minimum: int = 0
) -> int:
    raw = env.get(key, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{key} 必须是整数，当前值：{raw}") from None
    if value < minimum:
        raise ConfigError(f"{key} 不能小于 {minimum}，当前值：{value}")
    return value


def _parse_models(raw: str) -> dict[str, str]:
    models: dict[str, str] = {}
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        alias, sep, model_id = item.partition(":")
        alias, model_id = alias.strip(), model_id.strip()
        if not sep or not alias or not model_id:
            raise ConfigError(
                f"LLM_MODELS 格式应为「别名:模型ID，别名:模型ID」，当前有非法项：{item}"
            )
        if alias in models:
            raise ConfigError(f"模型别名重复：{alias}")
        models[alias] = model_id
    if not models:
        raise ConfigError("LLM_MODELS 未配置任何模型")
    return models


def load_prices(path: Path) -> dict[str, ModelPrice]:
    """从 JSON 文件加载模型单价。文件不存在时返回空（成本统计降级为不可用）。"""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path} 不是合法 JSON：{exc.msg}") from exc

    prices: dict[str, ModelPrice] = {}
    for item in data.get("prices", []):
        price = ModelPrice(
            model=item["model"],
            alias=item.get("alias", item["model"]),
            input_per_1m=float(item["input_per_1m"]),
            output_per_1m=float(item["output_per_1m"]),
            currency=item.get("currency", "CNY"),
            source=item.get("source", ""),
            fetched_at=item.get("fetched_at", ""),
        )
        prices[price.model] = price
    return prices


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """读取并校验配置。传入 env 便于测试，正常运行时从进程环境变量读取。"""
    if env is None:
        load_dotenv(ENV_FILE, override=False)
        import os

        env = os.environ

    api_key = env.get("LLM_API_KEY", "").strip()
    base_url = env.get("LLM_BASE_URL", "").strip()
    if not api_key:
        raise ConfigError("缺少 LLM_API_KEY，请在 .env 中配置")
    if not base_url:
        raise ConfigError("缺少 LLM_BASE_URL，请在 .env 中配置")

    raw_models = env.get("LLM_MODELS", "").strip()
    if not raw_models:
        raise ConfigError("请配置 LLM_MODELS（格式：别名:模型ID,别名:模型ID）")
    models = _parse_models(raw_models)

    default_model = env.get("LLM_DEFAULT_MODEL", "").strip()
    if not default_model:
        default_model = next(iter(models))
    if default_model not in models:
        raise ConfigError(
            f"LLM_DEFAULT_MODEL「{default_model}」不在 LLM_MODELS 中，"
            f"可用：{'、'.join(models)}"
        )

    prices_file = Path(env.get("MODEL_PRICES_FILE", "").strip() or DEFAULT_PRICES_FILE)

    return Settings(
        api_key=api_key,
        base_url=base_url,
        models=models,
        default_model=default_model,
        prices=load_prices(prices_file),
        temperature=_env_float(env, "LLM_TEMPERATURE", DEFAULT_TEMPERATURE),
        max_tokens=_env_int(env, "LLM_MAX_TOKENS", DEFAULT_MAX_TOKENS, minimum=1),
        timeout_seconds=_env_float(env, "LLM_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS),
        max_retries=_env_int(env, "LLM_MAX_RETRIES", DEFAULT_MAX_RETRIES),
        retry_backoff_seconds=_env_float(
            env, "LLM_RETRY_BACKOFF_SECONDS", DEFAULT_RETRY_BACKOFF_SECONDS
        ),
        max_input_chars=_env_int(
            env, "MAX_INPUT_CHARS", DEFAULT_MAX_INPUT_CHARS, minimum=1
        ),
        session_db_path=env.get("SESSION_DB_PATH", "data/sessions.db").strip()
        or "data/sessions.db",
        session_max_turns=_env_int(
            env, "SESSION_MAX_TURNS", DEFAULT_SESSION_MAX_TURNS, minimum=1
        ),
        max_tool_rounds=_env_int(
            env, "MAX_TOOL_ROUNDS", DEFAULT_MAX_TOOL_ROUNDS, minimum=1
        ),
        log_level=env.get("LOG_LEVEL", "INFO").strip().upper() or "INFO",
    )
