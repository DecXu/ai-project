"""工具注册表：唯一可执行入口。

原则：
- 只允许调用本注册表中显式注册的工具，模型不能自行编造工具名。
- 每个工具绑定一个 Pydantic 参数模型（见 tools/*.py），先解析、再校验、再执行。
- 不允许模型直接执行系统命令或任意 Python 代码。
- 未来接入 CRM 写入、发邮件、创建工单等会产生副作用的工具，必须在此显式注册，
  并增加权限校验与人工确认步骤，模型不可自主触发。
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel

# 函数名 -> 可执行函数
FUNCTIONS: dict[str, Callable] = {}
# 函数名 -> Pydantic 参数模型（用于先解析、再校验）
ARG_MODELS: dict[str, type[BaseModel]] = {}
# 函数名 -> 给模型看的工具用途说明
DESCRIPTIONS: dict[str, str] = {}


@dataclass
class ToolSpec:
    name: str
    function: Callable
    arg_model: type[BaseModel]
    description: str


def register(
    name: str,
    function: Callable,
    arg_model: type[BaseModel],
    description: str,
) -> None:
    """注册一个工具。重复注册会覆盖。"""
    if name in FUNCTIONS:
        raise ValueError(f"工具已注册：{name}")
    FUNCTIONS[name] = function
    ARG_MODELS[name] = arg_model
    DESCRIPTIONS[name] = description


def get_tool(name: str) -> ToolSpec | None:
    """按名称取工具；未注册返回 None（调用方需拒绝）。"""
    if name not in FUNCTIONS:
        return None
    return ToolSpec(
        name=name,
        function=FUNCTIONS[name],
        arg_model=ARG_MODELS[name],
        description=DESCRIPTIONS[name],
    )


def list_tools() -> list[ToolSpec]:
    return [
        ToolSpec(n, FUNCTIONS[n], ARG_MODELS[n], DESCRIPTIONS[n]) for n in FUNCTIONS
    ]


def build_openai_tools() -> list[dict]:
    """把注册表转成 OpenAI tools 声明（parameters 来自 Pydantic JSON Schema）。"""
    return [
        {
            "type": "function",
            "function": {
                "name": spec.name,
                "description": spec.description,
                "parameters": spec.arg_model.model_json_schema(),
            },
        }
        for spec in list_tools()
    ]


# ---------------------------------------------------------------- 自动发现与注册本目录下的工具

_TOOL_MODULES = ["solution_catalog", "roi_calculator"]


def _auto_register() -> None:
    """导入本目录下各工具模块，触发其中 register() 调用。"""
    for mod_name in _TOOL_MODULES:
        module_path = f"app.tools.{mod_name}"
        try:
            importlib.import_module(module_path)
        except Exception as exc:  # noqa: BLE001 - 工具加载失败不应阻断整个服务启动
            import logging

            logging.getLogger(__name__).warning(
                "加载工具模块 %s 失败：%s", module_path, exc
            )


_auto_register()
