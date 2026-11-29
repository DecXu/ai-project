"""会话管理 HTTP 接口。

启动：
    uvicorn session_app:app --reload

接口：
    POST   /sessions                     新建会话
    POST   /sessions/{id}/messages       追加一条消息（user / assistant）
    GET    /sessions/{id}/messages       读取历史（可裁剪）
    DELETE /sessions/{id}                清空/删除会话
"""

from __future__ import annotations

import os
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from session_service import SessionService

load_dotenv()

DB_PATH = os.getenv("SESSION_DB_PATH", "sessions.db")

app = FastAPI(title="Session Chat Demo")
service = SessionService(DB_PATH)


class MessageIn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20000)


@app.post("/sessions", status_code=201, summary="创建新会话")
def create_session() -> dict:
    return service.create_session()


@app.post("/sessions/{session_id}/messages", status_code=201, summary="追加一条消息")
def save_message(session_id: str, payload: MessageIn) -> dict:
    if not service.session_exists(session_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    return service.save_message(session_id, payload.role, payload.content)


@app.get("/sessions/{session_id}/messages", summary="读取会话历史")
def get_history(
    session_id: str,
    max_turns: int | None = Query(default=None, ge=1, le=100, description="裁剪保留最近 N 轮"),
) -> dict:
    if not service.session_exists(session_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    messages = service.get_history(session_id, max_turns=max_turns)
    return {"session_id": session_id, "count": len(messages), "messages": messages}


@app.delete("/sessions/{session_id}", summary="清空/删除会话")
def clear_session(session_id: str) -> dict:
    existed = service.clear_session(session_id)
    if not existed:
        raise HTTPException(status_code=404, detail="会话不存在")
    return {"session_id": session_id, "deleted": True}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
