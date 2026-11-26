"""会话层与配置层的单元测试。使用假的 client，不发起真实网络请求。"""

from __future__ import annotations

import unittest

from app.config import ConfigError, ModelConfig, load_config
from app.llm_client import ChatResult, LLMError, Usage
from app.session import ChatSession, SessionManager


def make_config(**overrides) -> object:
    """用假的环境变量构造配置，不读取真实 .env，也不会联网。"""
    env = {
        "LLM_API_KEY": "test-key",
        "LLM_BASE_URL": "https://example.com/v1",
        "LLM_MODELS": "fast:qwen-flash,strong:qwen-max",
        "LLM_TEMPERATURE": "0.5",
        "LLM_MAX_ROUNDS": "2",
    }
    env.update(overrides)
    return load_config(env=env)


class FakeClient:
    """记录收到的请求，按顺序返回预设回复或抛出预设异常。"""

    def __init__(
        self, replies: list[str] | None = None, error: Exception | None = None
    ):
        self.replies = list(replies or [])
        self.error = error
        self.calls: list[tuple[ModelConfig, list[dict[str, str]]]] = []
        self.total = Usage()

    def chat(
        self, model_config: ModelConfig, messages: list[dict[str, str]]
    ) -> ChatResult:
        # 存快照而非原列表：会话之后还会 append，留引用会让「当时发了什么」被改写
        self.calls.append((model_config, [dict(m) for m in messages]))
        if self.error is not None:
            raise self.error
        reply = self.replies.pop(0) if self.replies else f"回复{len(self.calls)}"
        usage = Usage(
            prompt_tokens=10, completion_tokens=5, total_tokens=15, requests=1
        )
        self.total.merge(usage)
        return ChatResult(
            reply=reply,
            model_alias=model_config.alias,
            model=model_config.model,
            usage=usage,
        )


class ConfigTest(unittest.TestCase):
    def test_parse_multiple_models(self):
        config = make_config()
        self.assertEqual(list(config.models), ["fast", "strong"])
        self.assertEqual(config.models["strong"].model, "qwen-max")
        self.assertEqual(config.models["fast"].temperature, 0.5)
        self.assertEqual(config.default_model, "fast")
        self.assertEqual(config.max_rounds, 2)

    def test_default_model_from_env(self):
        config = make_config(LLM_DEFAULT_MODEL="strong")
        self.assertEqual(config.default_model, "strong")
        self.assertEqual(config.get_model().model, "qwen-max")

    def test_missing_api_key(self):
        with self.assertRaises(ConfigError):
            make_config(LLM_API_KEY="")

    def test_bad_models_format(self):
        with self.assertRaises(ConfigError):
            make_config(LLM_MODELS="qwen-flash")

    def test_unknown_default_model(self):
        with self.assertRaises(ConfigError):
            make_config(LLM_DEFAULT_MODEL="missing")

    def test_invalid_max_rounds(self):
        with self.assertRaises(ConfigError):
            make_config(LLM_MAX_ROUNDS="abc")

    def test_get_unknown_model(self):
        with self.assertRaises(ConfigError):
            make_config().get_model("nope")


class ChatSessionTest(unittest.TestCase):
    def setUp(self):
        self.config = make_config()
        self.client = FakeClient(replies=["第一次回答", "第二次回答"])
        self.session = ChatSession(self.client, self.config, user="测试用户")

    def test_system_prompt_first(self):
        self.assertEqual(self.session.messages[0]["role"], "system")
        self.assertEqual(self.session.model_alias, "fast")

    def test_multi_turn_context_is_sent(self):
        self.session.ask("第一个问题")
        self.session.ask("第二个问题")

        _, second_messages = self.client.calls[1]
        roles = [m["role"] for m in second_messages]
        contents = [m["content"] for m in second_messages]
        self.assertEqual(roles, ["system", "user", "assistant", "user"])
        self.assertIn("第一个问题", contents)
        self.assertIn("第一次回答", contents)
        self.assertIn("第二个问题", contents)

    def test_clear_keeps_system_prompt(self):
        self.session.ask("会被清空的问题")
        self.session.clear()
        self.assertEqual(len(self.session.messages), 1)
        self.assertEqual(self.session.messages[0]["role"], "system")
        self.assertEqual(self.session.messages[0]["content"], self.config.system_prompt)

    def test_trim_context_keeps_recent_rounds(self):
        for index in range(4):
            self.session.ask(f"问题{index}")
        # max_rounds=2：system + 2 轮（4 条）
        self.assertEqual(len(self.session.messages), 5)
        self.assertEqual(self.session.messages[1]["role"], "user")
        self.assertIn("问题2", self.session.messages[1]["content"])
        self.assertIn("问题3", self.session.messages[3]["content"])

    def test_usage_accumulates_per_session(self):
        self.session.ask("一")
        self.session.ask("二")
        self.assertEqual(self.session.usage.requests, 2)
        self.assertEqual(self.session.usage.total_tokens, 30)

    def test_switch_model_is_used_on_next_call(self):
        self.session.switch_model("strong")
        result = self.session.ask("用更强的模型")
        model_config, _ = self.client.calls[0]
        self.assertEqual(model_config.model, "qwen-max")
        self.assertEqual(model_config.alias, "strong")
        self.assertEqual(result.model_alias, "strong")

    def test_switch_to_unknown_model_keeps_old(self):
        with self.assertRaises(ConfigError):
            self.session.switch_model("missing")
        self.assertEqual(self.session.model_alias, "fast")

    def test_failed_call_rolls_back_user_message(self):
        failing = ChatSession(FakeClient(error=LLMError("网络挂了")), self.config)
        before = failing.history()
        with self.assertRaises(LLMError):
            failing.ask("这条会失败")
        self.assertEqual(failing.history(), before)
        self.assertEqual(failing.usage.requests, 0)

    def test_empty_message_rejected(self):
        with self.assertRaises(ValueError):
            self.session.ask("   ")


class SessionManagerTest(unittest.TestCase):
    def setUp(self):
        self.config = make_config()
        self.client = FakeClient()
        self.manager = SessionManager(self.client, self.config, default_user="用户A")

    def test_users_have_isolated_sessions(self):
        self.manager.current.ask("A 的问题")
        session_b = self.manager.switch_user("用户B")
        self.assertEqual(len(session_b.messages), 1)
        session_a = self.manager.switch_user("用户A")
        self.assertEqual(len(session_a.messages), 3)

    def test_switch_user_reuses_existing_session(self):
        first = self.manager.current
        self.manager.switch_user("用户B")
        self.assertIs(self.manager.switch_user("用户A"), first)

    def test_clear_only_target_session(self):
        session_a = self.manager.current
        session_b = self.manager.switch_user("用户B")
        session_b.ask("B 的问题")
        self.manager.clear()
        self.assertEqual(len(session_b.messages), 1)
        self.assertEqual(len(session_a.messages), 1)

    def test_model_aliases_from_config(self):
        self.assertEqual(self.manager.model_aliases(), ["fast", "strong"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
