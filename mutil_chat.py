import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()


class ChatSession:
    """维护多轮对话消息，并在每次提问时带上完整上下文。"""

    def __init__(
        self,
        client: OpenAI,
        model: str,
        system_prompt: str,
        temperature: float = 0.3,
        max_rounds: int = 10,
    ):
        self.client = client
        self.model = model
        self.temperature = temperature
        self.max_rounds = max_rounds
        self.messages = [
            {"role": "system", "content": system_prompt},
        ]

    def add_user_message(self, content: str) -> None:
        self.messages.append({"role": "user", "content": content})

    def add_assistant_message(self, content: str) -> None:
        self.messages.append({"role": "assistant", "content": content})

    def get_messages(self) -> list[dict]:
        return self.messages

    def trim_context(self) -> None:
        """保留系统提示和最近 max_rounds 轮对话，并从用户消息开始。"""
        history = self.messages[1:]
        overflow = len(history) - self.max_rounds * 2
        if overflow <= 0:
            return
        drop = overflow if overflow % 2 == 0 else overflow + 1
        self.messages = [self.messages[0], *history[drop:]]

    def ask(self, content: str) -> str:
        self.add_user_message(content)
        self.trim_context()
        response = self.client.chat.completions.create(
            model=self.model,
            messages=self.get_messages(),
            temperature=self.temperature,
        )
        reply = response.choices[0].message.content or ""
        self.add_assistant_message(reply)
        print("Usage:", response.usage)
        return reply


def session_for_user(
    sessions: dict[str, ChatSession],
    client: OpenAI,
    model: str,
    user_name: str,
) -> ChatSession:
    """按用户名取出已有会话；没有则新建，避免不同用户共用一份消息。"""
    session = sessions.get(user_name)
    if session is None:
        session = ChatSession(
            client=client,
            model=model,
            system_prompt="你是一位专业的企业AI解决方案顾问。",
        )
        sessions[user_name] = session
    return session


def  main() -> None:
    model = os.getenv("LLM_MODEL")
    if not model:
        raise SystemExit("请在 .env 中设置 LLM_MODEL")

    client = OpenAI(
        api_key=os.getenv("LLM_API_KEY"),
        base_url=os.getenv("LLM_BASE_URL"),
    )
    sessions: dict[str, ChatSession] = {}
    current_user = "用户A"

    print("开始多轮对话。输入 /user 名字 切换用户，输入 exit 结束。")
    while True:
        content = input(f"{current_user}：").strip()
        if content.lower() in {"exit", "quit"}:
            break
        if content.startswith("/user "):
            user_name = content.removeprefix("/user ").strip()
            if not user_name:
                print("请在 /user 后面写用户名。")
                continue
            current_user = user_name
            print(f"已切换到 {current_user}")
            continue
        if not content:
            continue
        session = session_for_user(sessions, client, model, current_user)
        print("顾问：", session.ask(content))


if __name__ == "__main__":
    main()
