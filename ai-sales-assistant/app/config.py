"""配置加载：全部来自环境变量 / .env。

安全约定：api_key 只在构造 LLMClient 时使用，任何日志、异常信息、响应体都不得包含它。
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"

DEFAULT_TEMPERATURE = 0.0
DEFAULT_MAX_TOKENS = 2000
DEFAULT_TIMEOUT_SECONDS = 60.0
DEFAULT_MAX_RETRIES = 2
DEFAULT_RETRY_BACKOFF_SECONDS = 1.0
DEFAULT_MAX_INPUT_CHARS = 20000


class ConfigError(RuntimeError):
    """配置缺失或格式不合法。"""


class UnknownModelError(RuntimeError):
    """请求指定的模型不在允许列表中。"""


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str
    models: dict[str, str]  # 别名 -> 真实模型 ID
    default_model: str  # 别名
    temperature: float = DEFAULT_TEMPERATURE
    max_tokens: int = DEFAULT_MAX_TOKENS
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    max_retries: int = DEFAULT_MAX_RETRIES
    retry_backoff_seconds: float = DEFAULT_RETRY_BACKOFF_SECONDS
    max_input_chars: int = DEFAULT_MAX_INPUT_CHARS
    log_level: str = "INFO"

    @property
    def max_attempts(self) -> int:
        """总尝试次数 = 首次 + 重试次数，保证重试是有限的。"""
        return self.max_retries + 1

    def resolve_model(self, requested: str | None) -> tuple[str, str]:
        """把请求里的模型参数解析成 (别名, 模型ID)。

        允许传别名（flash）或真实模型 ID（qwen-max），两者都限定在配置白名单内，
        避免调用方随意指定任意模型。
        """
        key = (requested or self.default_model).strip()
        if key in self.models:
            return key, self.models[key]
        for alias, model_id in self.models.items():
            if model_id == key:
                return alias, model_id
        raise UnknownModelError(
            f"未知模型「{key}」，可用别名：{'、'.join(self.models)}"
        )

    def describe_models(self) -> list[dict[str, str | bool]]:
        return [
            {
                "alias": alias,
                "model": model_id,
                "is_default": alias == self.default_model,
            }
            for alias, model_id in self.models.items()
        ]


def _env_float(env: Mapping[str, str], key: str, default: float) -> float:
    raw = env.get(key, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        raise ConfigError(f"{key} 必须是数字，当前值：{raw}") from None


def _env_int(env: Mapping[str, str], key: str, default: int, *, minimum: int = 0) -> int:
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


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """读取并校验配置。传入 env 便于测试，正常运行时从进程环境变量读取。"""
    if env is None:
        load_dotenv(ENV_FILE, override=False)
        env = os.environ

    api_key = env.get("LLM_API_KEY", "").strip()
    base_url = env.get("LLM_BASE_URL", "").strip()
    if not api_key:
        raise ConfigError("缺少 LLM_API_KEY，请在 .env 中配置")
    if not base_url:
        raise ConfigError("缺少 LLM_BASE_URL，请在 .env 中配置")

    raw_models = env.get("LLM_MODELS", "").strip()
    legacy_model = env.get("LLM_MODEL", "").strip()
    if raw_models:
        models = _parse_models(raw_models)
    elif legacy_model:
        models = {legacy_model: legacy_model}
    else:
        raise ConfigError("请配置 LLM_MODELS（别名:模型ID）或 LLM_MODEL")

    default_model = env.get("LLM_DEFAULT_MODEL", "").strip()
    if not default_model:
        default_model = legacy_model if legacy_model in models else next(iter(models))
    if default_model not in models:
        raise ConfigError(
            f"LLM_DEFAULT_MODEL「{default_model}」不在 LLM_MODELS 中，"
            f"可用：{'、'.join(models)}"
        )

    return Settings(
        api_key=api_key,
        base_url=base_url,
        models=models,
        default_model=default_model,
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
        log_level=env.get("LOG_LEVEL", "INFO").strip().upper() or "INFO",
    )


def configure_logging(settings: Settings) -> None:
    """统一日志格式。注意：不记录 api_key，也不记录客户原文全文。"""
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        force=True,
    )
