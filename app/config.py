"""应用配置：统一从 .env / 环境变量读取模型、日志与对话参数。"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from dotenv import load_dotenv

DEFAULT_SYSTEM_PROMPT = "你是一位专业的企业AI解决方案顾问。"
DEFAULT_LOG_FILE = "logs/chat.log"
DEFAULT_TEMPERATURE = 0.3
DEFAULT_MAX_ROUNDS = 10


class ConfigError(RuntimeError):
    """配置缺失或格式不合法时抛出。"""


@dataclass(frozen=True)
class ModelConfig:
    """一个可选的模型：别名用于命令行切换，model 是真正传给 API 的模型 ID。"""

    alias: str
    model: str
    temperature: float = DEFAULT_TEMPERATURE
    description: str = ""


@dataclass
class AppConfig:
    api_key: str
    base_url: str
    models: dict[str, ModelConfig] = field(default_factory=dict)
    default_model: str = ""
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    max_rounds: int = DEFAULT_MAX_ROUNDS
    log_file: Path = Path(DEFAULT_LOG_FILE)
    log_level: str = "INFO"

    def get_model(self, alias: str | None = None) -> ModelConfig:
        key = (alias or self.default_model).strip()
        if key not in self.models:
            available = "、".join(self.models) or "（无）"
            raise ConfigError(f"未知模型「{key}」，可用模型：{available}")
        return self.models[key]


def _env_float(env: Mapping[str, str], key: str, default: float) -> float:
    raw = env.get(key, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        raise ConfigError(f"{key} 必须是数字，当前值：{raw}") from None


def _env_int(env: Mapping[str, str], key: str, default: int) -> int:
    raw = env.get(key, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{key} 必须是整数，当前值：{raw}") from None
    if value <= 0:
        raise ConfigError(f"{key} 必须大于 0，当前值：{value}")
    return value


def _parse_models(raw: str, temperature: float) -> dict[str, ModelConfig]:
    """解析 LLM_MODELS，格式为 别名:模型ID，多个之间用逗号分隔。"""
    models: dict[str, ModelConfig] = {}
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
        models[alias] = ModelConfig(
            alias=alias,
            model=model_id,
            temperature=temperature,
            description=f"{alias} -> {model_id}",
        )
    if not models:
        raise ConfigError("LLM_MODELS 未配置任何模型，请至少配置两个（别名:模型ID）")
    return models


def load_config(env: Mapping[str, str] | None = None) -> AppConfig:
    """读取配置。传入 env 便于测试，正常运行时从进程环境变量读取。"""
    if env is None:
        load_dotenv(override=False)
        env = os.environ

    api_key = env.get("LLM_API_KEY", "").strip()
    base_url = env.get("LLM_BASE_URL", "").strip()
    if not api_key:
        raise ConfigError("缺少 LLM_API_KEY，请在 .env 中配置")
    if not base_url:
        raise ConfigError("缺少 LLM_BASE_URL，请在 .env 中配置")

    temperature = _env_float(env, "LLM_TEMPERATURE", DEFAULT_TEMPERATURE)
    raw_models = env.get("LLM_MODELS", "").strip()
    legacy_model = env.get("LLM_MODEL", "").strip()
    if raw_models:
        models = _parse_models(raw_models, temperature)
    elif legacy_model:
        models = {
            legacy_model: ModelConfig(
                alias=legacy_model,
                model=legacy_model,
                temperature=temperature,
                description=f"{legacy_model}（来自 LLM_MODEL）",
            )
        }
    else:
        raise ConfigError("请配置 LLM_MODELS（别名:模型ID）或 LLM_MODEL")

    default_model = env.get("LLM_DEFAULT_MODEL", "").strip()
    if not default_model:
        # 未显式指定时，优先沿用旧写法 LLM_MODEL（若已并入列表），否则取列表第一个
        default_model = legacy_model if legacy_model in models else next(iter(models))
    if default_model not in models:
        raise ConfigError(
            f"LLM_DEFAULT_MODEL「{default_model}」不在 LLM_MODELS 中，可用：{'、'.join(models)}"
        )

    return AppConfig(
        api_key=api_key,
        base_url=base_url,
        models=models,
        default_model=default_model,
        system_prompt=env.get("LLM_SYSTEM_PROMPT", "").strip() or DEFAULT_SYSTEM_PROMPT,
        max_rounds=_env_int(env, "LLM_MAX_ROUNDS", DEFAULT_MAX_ROUNDS),
        log_file=Path(env.get("LOG_FILE", "").strip() or DEFAULT_LOG_FILE),
        log_level=env.get("LOG_LEVEL", "INFO").strip().upper() or "INFO",
    )


def setup_logging(config: AppConfig) -> None:
    """同时输出到控制台和日志文件，便于事后排查。"""
    config.log_file.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=getattr(logging, config.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        handlers=[
            logging.FileHandler(config.log_file, encoding="utf-8"),
            logging.StreamHandler(),
        ],
        # force=True：重复调用时先清掉已有 handler，避免日志被写两遍
        force=True,
    )
