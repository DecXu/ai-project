"""会话记忆服务：把"对话连续性"从 Checkpointer 的现场地址里独立出来。

设计要点：
- **现场地址（thread_id）** 由 Checkpointer 管理，每条请求独立一条 thread，
  只负责"保存/暂停/恢复这一次执行"；
- **对话连续性（多轮记忆）** 由本服务按 ``session_id`` 维护一份轻量 transcript，
  进门时显式拼进输入消息，结束时不依赖 thread 复用。

transcript 只保留"问 / 答"对话轮次（user / assistant 文本），**不保留工具调用与
中间 ToolMessage** —— 这样回放给模型时不会出现"悬空 tool_calls"（OpenAI 要求
tool_calls 后必须跟 tool 结果），历史也天然可 JSON 序列化。
"""

import json

from ..config import Settings, get_settings
from ..persistence.database import get_connection


class SessionMemoryService:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def get_transcript(self, session_id: str) -> list[dict[str, str]]:
        """返回该 session 的对话轮次：[{"role": "user"/"assistant", "content": str}, ...]。"""
        with get_connection(self.settings) as conn:
            row = conn.execute(
                "SELECT transcript FROM session_memory WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if row is None:
            return []
        try:
            data = json.loads(row["transcript"] or "[]")
        except (TypeError, ValueError):
            return []
        return [t for t in data if isinstance(t, dict) and t.get("content")]

    def append_turn(self, session_id: str, question: str, answer: str) -> None:
        """追加一轮问答到该 session 的 transcript。"""
        transcript = self.get_transcript(session_id)
        if question:
            transcript.append({"role": "user", "content": question})
        if answer:
            transcript.append({"role": "assistant", "content": answer})
        payload = json.dumps(transcript, ensure_ascii=False)
        with get_connection(self.settings) as conn:
            conn.execute(
                "INSERT INTO session_memory(session_id, transcript) VALUES(?, ?) "
                "ON CONFLICT(session_id) DO UPDATE SET "
                "transcript = excluded.transcript, updated_at = CURRENT_TIMESTAMP",
                (session_id, payload),
            )

    def clear(self, session_id: str) -> bool:
        with get_connection(self.settings) as conn:
            cur = conn.execute(
                "DELETE FROM session_memory WHERE session_id = ?", (session_id,)
            )
            return cur.rowcount > 0
