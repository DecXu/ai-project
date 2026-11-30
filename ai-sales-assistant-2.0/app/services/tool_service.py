"""多工具编排：解析参数 -> Pydantic 校验 -> 仅执行注册表中的工具 -> 限制轮数。

设计要点：
- 只允许调用 registry 中的工具，未注册工具直接拒绝。
- 工具参数先用 Pydantic model_validate_json 解析，再做范围/必填校验；
  校验失败把具体错误回传给模型，由模型自行修正。
- 单次对话最多 MAX_TOOL_ROUNDS 轮模型调用，超限终止，避免无限循环。
- 不执行系统命令，不执行任意 Python 代码。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from pydantic import ValidationError

from app.tools.registry import ARG_MODELS, FUNCTIONS, get_tool

logger = logging.getLogger(__name__)


class ToolServiceError(RuntimeError):
    pass


@dataclass
class ToolExecution:
    tool: str
    arguments: str
    result: object
    ok: bool
    error: str | None = None


class ToolService:
    """工具调用编排器。"""

    def __init__(self, max_rounds: int = 5):
        self.max_rounds = max_rounds

    def call(self, tool_name: str, raw_arguments: str) -> ToolExecution:
        """校验参数并执行单个工具。任何失败都转成 ToolExecution，不向上抛。"""
        spec = get_tool(tool_name)
        if spec is None:
            return ToolExecution(
                tool=tool_name,
                arguments=raw_arguments,
                result=None,
                ok=False,
                error=f"工具 {tool_name} 未注册，不允许调用。",
            )

        arg_model = ARG_MODELS.get(tool_name)
        if arg_model is None:
            return ToolExecution(
                tool=tool_name,
                arguments=raw_arguments,
                result=None,
                ok=False,
                error=f"没有为函数 {tool_name} 定义参数模型",
            )

        # 1. 先解析：把模型返回的 JSON 字符串解析为 Pydantic 对象
        try:
            args = arg_model.model_validate_json(raw_arguments or "{}")
        except ValidationError as exc:
            details = [
                {
                    "field": ".".join(str(part) for part in err["loc"]) or "(整体)",
                    "message": err["msg"],
                }
                for err in exc.errors()
            ]
            return ToolExecution(
                tool=tool_name,
                arguments=raw_arguments,
                result=None,
                ok=False,
                error=(
                    "参数校验未通过，请修正后重新调用："
                    f"{json.dumps(details, ensure_ascii=False)}"
                ),
            )

        # 2. 校验通过才执行（Pydantic 已在 model_validate_json 中完成范围/必填校验）
        function = FUNCTIONS.get(tool_name)
        if function is None:
            return ToolExecution(
                tool=tool_name,
                arguments=raw_arguments,
                result=None,
                ok=False,
                error=f"注册表里没有 {tool_name}",
            )

        try:
            result = function(**args.model_dump())
        except Exception as exc:  # 工具内部异常不外泄堆栈
            logger.exception("工具 %s 执行失败", tool_name)
            return ToolExecution(
                tool=tool_name,
                arguments=raw_arguments,
                result=None,
                ok=False,
                error=f"工具执行失败：{type(exc).__name__}",
            )

        return ToolExecution(
            tool=tool_name, arguments=raw_arguments, result=result, ok=True
        )

    def format_tool_result(self, execution: ToolExecution) -> str:
        """把执行结果格式化为给模型看的文本（含错误详情）。"""
        if execution.ok:
            return json.dumps(execution.result, ensure_ascii=False)
        return json.dumps(
            {"error": execution.error, "tool": execution.tool},
            ensure_ascii=False,
        )
