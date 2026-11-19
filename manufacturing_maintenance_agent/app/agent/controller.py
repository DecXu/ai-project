"""Agent 控制器：基于 tool calling 的推理循环。

流程：
    系统提示 + 用户问题
      → 模型（声明工具）→ 若请求工具则执行并回填，循环
      → 不再请求工具则输出最终回答（或达到步数上限兜底）
      → 收集检索证据为 citations，并做安全后处理

支持注入 llm_client / executor，便于离线测试。
"""

import json
import logging
import time
from collections.abc import Callable
from typing import Any

from ..config import Settings, get_settings
from ..safety.rules import apply_safety_policy, build_safety_context
from ..services.llm_client import LLMClient
from ..tools.registry import TOOL_SPECS, execute_tool
from .prompts import build_system_prompt
from .state import AgentResult, AgentState

logger = logging.getLogger(__name__)

_STEP_LIMIT_MESSAGE = "已达到最大推理步数，先给出当前掌握的信息，请缩小问题范围或补充更具体的设备/报警信息后重试。"


class AgentController:
    def __init__(
        self,
        settings: Settings | None = None,
        llm_client: Any | None = None,
        executor: Callable[[str, dict], Any] | None = None,
        tool_specs: list[dict] | None = None,
    ):
        self.settings = settings or get_settings()
        self.llm = llm_client or LLMClient(self.settings)
        self.executor = executor or execute_tool
        self.tool_specs = TOOL_SPECS if tool_specs is None else tool_specs

    def run(
        self,
        question: str,
        model: str | None = None,
        max_steps: int | None = None,
    ) -> AgentResult:
        started = time.perf_counter()
        max_steps = max_steps or self.settings.agent_max_steps

        safety_context = build_safety_context(question)
        state = AgentState(question=question)
        state.messages = [
            {"role": "system", "content": build_system_prompt(safety_context)},
            {"role": "user", "content": question},
        ]

        model_alias = ""
        model_id = ""
        usage_total = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        answer: str | None = None

        for step in range(1, max_steps + 1):
            state.steps_used = step

            response = self.llm.chat(state.messages, tools=self.tool_specs, model=model)
            message = response["message"]
            model_alias = response.get("model_alias", model_alias)
            model_id = response.get("model_id", model_id)
            for key, value in (response.get("usage") or {}).items():
                usage_total[key] = usage_total.get(key, 0) + int(value or 0)

            tool_calls = getattr(message, "tool_calls", None)
            if not tool_calls:
                answer = message.content or ""
                break

            # 回填 assistant 消息（含 tool_calls）
            state.messages.append(message.model_dump(exclude_none=True))

            for tool_call in tool_calls:
                tool_name = tool_call.function.name
                arguments, parse_error = self._parse_arguments(
                    tool_call.function.arguments
                )

                if parse_error:
                    result: dict[str, Any] = {"success": False, "error": parse_error}
                else:
                    result = self.executor(tool_name, arguments)

                ok = (
                    bool(result.get("success", True))
                    if isinstance(result, dict)
                    else True
                )
                state.trace.append(
                    {
                        "step": step,
                        "tool_name": tool_name,
                        "arguments": arguments,
                        "ok": ok,
                        "observation": result,
                        "error": (
                            result.get("error") if isinstance(result, dict) else None
                        ),
                    }
                )
                self._collect_citations(state, result)

                state.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )

        if answer is None:
            answer = _STEP_LIMIT_MESSAGE

        answer, safety_notes = apply_safety_policy(question, answer)
        for note in safety_notes:
            if note not in state.safety_notes:
                state.safety_notes.append(note)

        latency_ms = int((time.perf_counter() - started) * 1000)
        return AgentResult(
            answer=answer,
            state=state,
            model_alias=model_alias,
            model=model_id,
            usage=usage_total,
            latency_ms=latency_ms,
        )

    @staticmethod
    def _parse_arguments(raw: str | None) -> tuple[dict[str, Any], str | None]:
        if not raw:
            return {}, None
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            return {}, f"工具参数不是合法 JSON：{exc}"
        if not isinstance(parsed, dict):
            return {}, "工具参数必须是 JSON 对象"
        return parsed, None

    @staticmethod
    def _collect_citations(state: AgentState, result: Any) -> None:
        if not isinstance(result, dict):
            return
        items = result.get("results")
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict) or "doc_id" not in item:
                continue
            state.add_citation(
                {
                    "doc_id": item.get("doc_id", ""),
                    "page": item.get("page"),
                    "equipment_id": item.get("equipment_id"),
                    "doc_type": item.get("doc_type"),
                    "section": item.get("section"),
                    "content": item.get("content", ""),
                    "score": item.get("score"),
                    "is_simulated": bool(item.get("is_simulated", False)),
                }
            )


def run_agent(
    question: str, model: str | None = None, max_steps: int | None = None
) -> dict[str, Any]:
    """便捷函数：运行一次 Agent 并返回可序列化结果。"""
    controller = AgentController()
    return controller.run(question, model=model, max_steps=max_steps).to_response_dict()
