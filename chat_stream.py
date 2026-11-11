"""流式输出实验：把模型的流式响应包装成 SSE 接口。

运行：
    python chat_stream.py
    # 或 uvicorn chat_stream:app --reload

然后：
    curl -N -X POST http://127.0.0.1:8000/chat/stream \
      -H 'Content-Type: application/json' \
      -d '{"messages":[{"role":"user","content":"请解释企业为什么需要RAG知识库"}]}'

流式相比 chat.py 的差异只有三处：
1. stream=True —— 模型以 SSE 逐块返回，不再等完整响应
2. 读 chunk.choices[0].delta.content 增量输出
3. usage 默认拿不到，需要 stream_options={"include_usage": True} 才会在末尾单独给一块
"""

import json
import os
from collections.abc import AsyncIterator
from typing import Literal

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

load_dotenv()

MODEL_NAME = os.getenv("LLM_MODEL")
TEMPERATURE = 0.3


def make_client() -> AsyncOpenAI:
    return AsyncOpenAI(
        api_key=os.getenv("LLM_API_KEY"),
        base_url=os.getenv("LLM_BASE_URL"),
    )


async def stream_reply(
    client: AsyncOpenAI,
    messages: list[dict[str, str]],
    model: str | None = None,
) -> AsyncIterator[dict]:
    """逐块产出事件：delta 是增量文本，done 是收尾统计。"""
    stream = await client.chat.completions.create(
        model=model or MODEL_NAME,
        messages=messages,
        temperature=TEMPERATURE,
        stream=True,
        # 不加这一项，流末尾不会单独返回 usage
        stream_options={"include_usage": True},
    )

    usage = None
    finish_reason: str | None = None

    async for chunk in stream:
        if chunk.usage:
            # 末尾会单独来一块只带 usage、choices 为空的 chunk
            usage = chunk.usage

        if not chunk.choices:
            continue

        choice = chunk.choices[0]
        if choice.delta.content:
            yield {"type": "delta", "content": choice.delta.content}

        if choice.finish_reason:
            finish_reason = choice.finish_reason

    yield {
        "type": "done",
        "finish_reason": finish_reason,
        "usage": None
        if usage is None
        else {
            "prompt_tokens": usage.prompt_tokens,
            "completion_tokens": usage.completion_tokens,
            "total_tokens": usage.total_tokens,
        },
    }


app = FastAPI(title="Chat Stream Demo")


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=20000)


class ChatRequest(BaseModel):
    messages: list[Message] = Field(
        min_length=1,
        max_length=50,
        description="对话消息列表，按时间顺序排列，最后一条通常是 user",
    )
    model: str | None = Field(
        default=None,
        description="模型 ID，不传则使用 .env 里的 LLM_MODEL",
    )


def _sse(payload: dict) -> str:
    """SSE 帧格式：一行 data: 加一个空行。"""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@app.post("/chat/stream")
async def chat_stream(payload: ChatRequest) -> StreamingResponse:
    messages = [message.model_dump() for message in payload.messages]

    async def event_stream() -> AsyncIterator[str]:
        client = make_client()
        try:
            async for event in stream_reply(client, messages, payload.model):
                yield _sse(event)
        except Exception as exc:
            # 响应头已经发出去了，错误只能以帧的形式告诉调用方
            yield _sse(
                {"type": "error", "error": type(exc).__name__, "message": str(exc)}
            )
        finally:
            await client.close()

        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            # 关掉 nginx 等反向代理的缓冲，否则流会被攒成一整段
            "X-Accel-Buffering": "no",
        },
    )


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
