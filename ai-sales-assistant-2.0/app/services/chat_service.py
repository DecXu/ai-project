"""对话业务编排：/chat 与 /chat/stream。

流程：
1. 从会话取历史（上下文裁剪）；
2. 循环调用模型（最多 MAX_TOOL_ROUNDS 轮）：
   - 无工具调用 -> 产出最终回答，结束；
   - 有工具调用 -> 校验参数 -> 仅执行注册表工具 -> 将结果回传模型，继续下一轮。
3. 累计 Token 用量，计算成本，保存会话消息。
4. 流式模式以逐事件产出 delta / tool_call / final。
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator

from fastapi import HTTPException

from app.config import Settings
from app.llm_client import LLMClient, LLMError
from app.prompts import build_system_prompt
from app.schemas import ChatResponse, ToolCallResult, UsageInfo
from app.services.session_service import SessionService
from app.services.tool_service import ToolService
from app.services.usage_tracker import accumulate_usage, compute_cost

logger = logging.getLogger(__name__)


class ChatService:
    def __init__(
        self,
        settings: Settings,
        session_service: SessionService,
        tool_service: ToolService,
        llm_client: LLMClient,
    ):
        self.settings = settings
        self.session_service = session_service
        self.tool_service = tool_service
        self.llm_client = llm_client

    # ---------------------------------------------------------------- 普通对话

    async def chat(
        self, session_id: str, message: str, model: str | None
    ) -> ChatResponse:
        if not self.session_service.session_exists(session_id):
            raise HTTPException(status_code=404, detail="会话不存在")

        # 保存用户消息
        self.session_service.save_message(session_id, "user", message)

        # 构造带系统提示的上下文
        model_alias, model_id = self.settings.resolve_model(model)
        history = self.session_service.get_history(
            session_id, max_turns=self.settings.session_max_turns
        )
        messages: list[dict[str, object]] = [
            {"role": "system", "content": build_system_prompt()}
        ]
        messages.extend(history)

        total_usage = UsageInfo()
        tool_results: list[ToolCallResult] = []
        rounds = 0
        final_content = ""

        for round_no in range(1, self.settings.max_tool_rounds + 1):
            rounds = round_no
            try:
                result = await self.llm_client.complete(
                    model_alias=model_alias,
                    model=model_id,
                    messages=messages,
                    tools=self._openai_tools(),
                    tool_choice="required" if round_no > 1 and tool_results else "auto",
                )
            except LLMError as exc:
                logger.error("chat 失败 session=%s code=%s", session_id, exc.code)
                raise HTTPException(
                    status_code=exc.status_code, detail=f"模型调用失败：{exc.code}"
                ) from exc

            accumulate_usage(total_usage, result.usage)
            # assistant 消息里的 tool_calls 必须是 OpenAI 标准格式：
            # {"id", "type": "function", "function": {"name", "arguments"}}
            # 否则多轮回传时服务商会以 400 拒绝。
            assistant_message: dict[str, object] = {
                "role": "assistant",
                "content": result.content or None,
            }
            if result.tool_calls:
                assistant_message["tool_calls"] = [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {
                            "name": tc["name"],
                            "arguments": tc["arguments"],
                        },
                    }
                    for tc in result.tool_calls
                ]
            messages.append(assistant_message)

            if not result.tool_calls:
                final_content = result.content
                break

            # 有工具调用：逐个执行，把结果作为 tool 消息回传
            for tc in result.tool_calls:
                execution = self.tool_service.call(tc["name"], tc["arguments"])
                tool_results.append(
                    ToolCallResult(
                        tool=tc["name"],
                        arguments=tc["arguments"],
                        result=execution.result
                        if execution.ok
                        else {"error": execution.error},
                    )
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": self.tool_service.format_tool_result(execution),
                    }
                )
            # 继续下一轮，让模型根据工具结果组织最终回答
        else:
            # 用完全部轮数仍未给出最终回答
            if not final_content:
                final_content = (
                    "已达到最大工具调用轮数，未能得到最终回答，请简化问题后再试。"
                )

        # 保存助手最终回答
        self.session_service.save_message(session_id, "assistant", final_content)

        cost = compute_cost(
            model_id,
            total_usage.prompt_tokens,
            total_usage.completion_tokens,
            self.settings,
        )

        logger.info(
            "chat 完成 session=%s model=%s rounds=%d tokens=%d",
            session_id,
            model_id,
            rounds,
            total_usage.total_tokens,
        )

        return ChatResponse(
            session_id=session_id,
            content=final_content,
            tool_calls=tool_results,
            rounds=rounds,
            usage=total_usage,
            cost=cost,
            model_alias=model_alias,
            model=model_id,
        )

    # ---------------------------------------------------------------- 流式对话

    async def chat_stream(
        self, session_id: str, message: str, model: str | None
    ) -> AsyncIterator[str]:
        if not self.session_service.session_exists(session_id):
            yield json.dumps(
                {"type": "error", "data": {"code": 404, "message": "会话不存在"}},
                ensure_ascii=False,
            )
            return

        self.session_service.save_message(session_id, "user", message)

        model_alias, model_id = self.settings.resolve_model(model)
        history = self.session_service.get_history(
            session_id, max_turns=self.settings.session_max_turns
        )
        messages: list[dict[str, object]] = [
            {"role": "system", "content": build_system_prompt()}
        ]
        messages.extend(history)

        total_usage = UsageInfo()
        tool_results: list[ToolCallResult] = []
        final_content_parts: list[str] = []

        for round_no in range(1, self.settings.max_tool_rounds + 1):
            round_had_tool_calls = False
            try:
                async for event in self.llm_client.stream_complete(
                    model_alias=model_alias,
                    model=model_id,
                    messages=messages,
                    tools=self._openai_tools(),
                    tool_choice="auto",
                ):
                    # 文本 delta
                    if event.content:
                        final_content_parts.append(event.content)
                        yield json.dumps(
                            {"type": "delta", "data": {"content": event.content}},
                            ensure_ascii=False,
                        )
                    # 累计 usage（流结束事件携带 usage）
                    if event.usage.total_tokens:
                        accumulate_usage(total_usage, event.usage)
                    # 工具调用（流结束事件携带）
                    if event.tool_calls:
                        round_had_tool_calls = True
                        # 先补全标准格式的 assistant 消息，再回传工具结果
                        messages.append(
                            {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": tc["id"],
                                        "type": "function",
                                        "function": {
                                            "name": tc["name"],
                                            "arguments": tc["arguments"],
                                        },
                                    }
                                    for tc in event.tool_calls
                                ],
                            }
                        )
                        for tc in event.tool_calls:
                            execution = self.tool_service.call(
                                tc["name"], tc["arguments"]
                            )
                            tool_results.append(
                                ToolCallResult(
                                    tool=tc["name"],
                                    arguments=tc["arguments"],
                                    result=execution.result
                                    if execution.ok
                                    else {"error": execution.error},
                                )
                            )
                            yield json.dumps(
                                {
                                    "type": "tool_call",
                                    "data": {
                                        "tool": tc["name"],
                                        "arguments": tc["arguments"],
                                        "result": execution.result
                                        if execution.ok
                                        else {"error": execution.error},
                                    },
                                },
                                ensure_ascii=False,
                            )
                            messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc["id"],
                                    "content": self.tool_service.format_tool_result(
                                        execution
                                    ),
                                }
                            )
                        # 工具执行完后需要再调一次模型把结果组织成回答；进入下一轮
                        break
            except LLMError as exc:
                logger.error(
                    "chat_stream 失败 session=%s code=%s", session_id, exc.code
                )
                yield json.dumps(
                    {
                        "type": "error",
                        "data": {"code": exc.status_code, "message": exc.code},
                    },
                    ensure_ascii=False,
                )
                return

            # 本轮未产生工具调用，说明模型已给出最终文本，流式对话结束
            if not round_had_tool_calls:
                break

        final_content = "".join(final_content_parts)
        if round_had_tool_calls and not final_content:
            # 用完全部轮数仍未给出最终文本
            final_content = (
                "已达到最大工具调用轮数，未能得到最终回答，请简化问题后再试。"
            )

        self.session_service.save_message(session_id, "assistant", final_content)

        cost = compute_cost(
            model_id,
            total_usage.prompt_tokens,
            total_usage.completion_tokens,
            self.settings,
        )

        yield json.dumps(
            {
                "type": "final",
                "data": {
                    "content": final_content,
                    "tool_calls": [
                        {
                            "tool": t.tool,
                            "arguments": t.arguments,
                            "result": t.result,
                        }
                        for t in tool_results
                    ],
                    "usage": {
                        "prompt_tokens": total_usage.prompt_tokens,
                        "completion_tokens": total_usage.completion_tokens,
                        "total_tokens": total_usage.total_tokens,
                    },
                    "cost": cost.model_dump() if cost else None,
                    "model_alias": model_alias,
                    "model": model_id,
                },
            },
            ensure_ascii=False,
        )

    # ---------------------------------------------------------------- 内部工具

    def _openai_tools(self) -> list[dict]:
        from app.tools.registry import build_openai_tools

        return build_openai_tools()
