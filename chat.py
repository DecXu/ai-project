"""多轮对话 CLI，接入 SessionService 做持久化与上下文裁剪。

- 每个会话有独立 session_id，消息存 SQLite，重启后仍在；
- 每轮把历史（经 build_context 裁剪）连同 system 提示发给模型；
- 支持 /history 查看、/clear 清空并新建会话、/exit 退出。

运行：
    python chat.py
    # 续接已有会话：SESSION_ID=xxx python chat.py
"""

from __future__ import annotations

import os

from dotenv import load_dotenv
from openai import OpenAI

from session_service import SessionService, build_context

load_dotenv()

SYSTEM_PROMPT = "你是一位专业的企业AI解决方案顾问。"
MODEL = os.getenv("LLM_MODEL")
TEMPERATURE = 0.3
MAX_TURNS = int(os.getenv("MAX_TURNS", "10"))
DB_PATH = os.getenv("SESSION_DB_PATH", "sessions.db")


def make_client() -> OpenAI:
    return OpenAI(
        api_key=os.getenv("LLM_API_KEY"),
        base_url=os.getenv("LLM_BASE_URL"),
    )


def build_messages(history: list[dict]) -> list[dict]:
    """system 提示 + 经裁剪的历史，且只保留 role/content 两个字段。"""
    clean = [{"role": m["role"], "content": m["content"]} for m in history]
    full = [{"role": "system", "content": SYSTEM_PROMPT}, *clean]
    return build_context(full, max_turns=MAX_TURNS)


def main() -> None:
    client = make_client()
    service = SessionService(DB_PATH)

    resume = os.getenv("SESSION_ID")
    if resume and service.session_exists(resume):
        session_id = resume
        print(f"继续会话：{session_id}")
    else:
        session_id = service.create_session()["session_id"]
        print(f"新建会话：{session_id}")
    print("输入 /history 查看历史，/clear 清空并新建，/exit 退出。\n")

    while True:
        try:
            user_input = input("你：").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见。")
            break
        if not user_input:
            continue

        command = user_input.lower()
        if command in {"/exit", "/quit"}:
            print("再见。")
            break
        if command == "/history":
            history = service.get_history(session_id)
            if not history:
                print("（当前会话暂无历史）")
            for message in history:
                print(f"  [{message['role']}] {message['content']}")
            print()
            continue
        if command == "/clear":
            service.clear_session(session_id)
            session_id = service.create_session()["session_id"]
            print(f"已清空并新建会话：{session_id}\n")
            continue

        # 1) 先存用户消息
        service.save_message(session_id, "user", user_input)

        # 2) 读取历史（含刚存的问题），裁剪后发给模型
        history = service.get_history(session_id)
        messages = build_messages(history)

        response = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            temperature=TEMPERATURE,
        )
        reply = (response.choices[0].message.content or "").strip()

        # 3) 再存助手回复
        service.save_message(session_id, "assistant", reply)
        print(f"助手：{reply}")
        if response.usage:
            print(f"  （tokens: {response.usage.total_tokens}）")
        print()


if __name__ == "__main__":
    main()
