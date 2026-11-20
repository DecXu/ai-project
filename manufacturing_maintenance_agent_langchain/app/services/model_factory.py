"""模型工厂：把配置里的模型别名映射成 LangChain 的 ChatOpenAI 实例。

集中在这里，便于后续切换模型/参数，也方便学习 ChatOpenAI 的各种设置。
"""

from langchain_openai import ChatOpenAI

from ..config import Settings, get_settings


def build_chat_model(
    settings: Settings | None = None,
    alias: str | None = None,
    *,
    temperature: float | None = None,
    max_tokens: int | None = None,
    streaming: bool = False,
) -> ChatOpenAI:
    """构建一个 ChatOpenAI（DashScope OpenAI 兼容接口）。"""
    settings = settings or get_settings()
    _, model_id = settings.resolve_model(alias)
    return ChatOpenAI(
        model=model_id,
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key or "missing",
        temperature=settings.llm_temperature if temperature is None else temperature,
        max_tokens=settings.llm_max_tokens if max_tokens is None else max_tokens,
        timeout=settings.llm_timeout,
        streaming=streaming,
    )


def build_structured_model(
    schema, settings: Settings | None = None, alias: str | None = None
):
    """返回绑定结构化输出（json_schema）的模型，用于后置抽取。"""
    model = build_chat_model(settings, alias)
    return model.with_structured_output(schema, method="json_schema")
