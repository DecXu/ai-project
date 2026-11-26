"""会话管理：多轮上下文、模型切换、清空会话与按会话的用量统计。"""

from __future__ import annotations

import logging

from .config import AppConfig, ModelConfig
from .llm_client import ChatResult, LLMClient, Usage

logger = logging.getLogger(__name__)

DEFAULT_USER = "用户"


class ChatSession:
    """一个用户的一段对话。messages 始终以 system 提示打头。"""

    def __init__(
        self,
        client: LLMClient,
        config: AppConfig,
        user: str = DEFAULT_USER,
        model_alias: str | None = None,
    ):
        self.client = client
        self.config = config
        self.user = user
        self.model_alias = config.get_model(model_alias).alias
        self.messages: list[dict[str, str]] = [
            {"role": "system", "content": config.system_prompt}
        ]
        self.usage = Usage()
        logger.info("新建会话 user=%s model=%s", self.user, self.model_alias)

    @property
    def model_config(self) -> ModelConfig:
        return self.config.get_model(self.model_alias)

    def ask(self, content: str) -> ChatResult:
        content = content.strip()
        if not content:
            raise ValueError("消息内容不能为空")

        self.messages.append({"role": "user", "content": content})
        self.trim_context()
        try:
            # 传副本，避免 client 层意外修改会话内保存的上下文
            result = self.client.chat(self.model_config, list(self.messages))
        except Exception:
            # 失败时回滚这条用户消息，避免下一轮带着没有回答的上下文继续问
            self.messages.pop()
            logger.warning("会话请求失败已回滚 user=%s", self.user)
            raise

        self.messages.append({"role": "assistant", "content": result.reply})
        self.usage.merge(result.usage)
        logger.info(
            "会话完成 user=%s model=%s 累计=%s",
            self.user,
            self.model_alias,
            self.usage,
        )
        return result

    def trim_context(self) -> None:
        """只保留最近 max_rounds 轮对话，且裁剪后仍从用户消息开始。"""
        limit = self.config.max_rounds * 2
        history = self.messages[1:]
        overflow = len(history) - limit
        if overflow <= 0:
            return
        # 超出的条数为奇数时（trim_context在提问和回复之间）多丢一条，确保裁剪后紧跟 system 的是 user 消息，
        # 否则会出现「首条是 assistant」的不合法上下文
        drop = overflow if overflow % 2 == 0 else overflow + 1
        self.messages = [self.messages[0], *history[drop:]]
        logger.debug("裁剪上下文 user=%s 丢弃=%d", self.user, drop)

    def clear(self) -> None:
        """清空对话历史，保留 system 提示；已累计的用量不清零，便于对账。"""
        self.messages = [{"role": "system", "content": self.config.system_prompt}]
        logger.info("清空会话 user=%s", self.user)

    def switch_model(self, alias: str) -> str:
        self.model_alias = self.config.get_model(alias).alias
        logger.info("切换模型 user=%s -> %s", self.user, self.model_alias)
        return self.model_alias

    def history(self) -> list[dict[str, str]]:
        return [dict(message) for message in self.messages]

    def __repr__(self) -> str:  # pragma: no cover - 仅调试用
        return f"<ChatSession user={self.user} model={self.model_alias} rounds={(len(self.messages) - 1) // 2}>"


class SessionManager:
    """管理多个用户的会话，并记录当前活跃会话。"""

    def __init__(
        self, client: LLMClient, config: AppConfig, default_user: str = DEFAULT_USER
    ):
        self.client = client
        self.config = config
        self.sessions: dict[str, ChatSession] = {}
        self.current = self.get_or_create(default_user)

    def get_or_create(self, user: str) -> ChatSession:
        name = user.strip() or DEFAULT_USER
        session = self.sessions.get(name)
        if session is None:
            session = ChatSession(self.client, self.config, user=name)
            self.sessions[name] = session
        return session

    def switch_user(self, user: str) -> ChatSession:
        self.current = self.get_or_create(user)
        return self.current

    def clear(self, user: str | None = None) -> ChatSession:
        session = self.get_or_create(user) if user else self.current
        session.clear()
        return session

    def model_aliases(self) -> list[str]:
        return list(self.config.models)

    def usage_report(self) -> dict[str, dict[str, int]]:
        report = {
            alias: self.client.usage_for(alias).as_dict()
            for alias in self.config.models
        }
        report["__total__"] = self.client.total_usage().as_dict()
        return report
