"""服务层测试：用假 client 覆盖重试、错误分类与输出校验，不发真实请求。"""

from __future__ import annotations

import asyncio
import json

import pytest

from app.config import Settings, UnknownModelError
from app.llm_client import LLMError, LLMResult
from app.schemas import UsageInfo
from app.service import AnalysisService, InputError, OutputInvalidError, parse_analysis

VALID_ANALYSIS = {
    "company_industry": "物流",
    "company_background": "区域性物流企业",
    "business_pains": [{"content": "客服手动查多系统", "evidence": "客服需要手动查询多个系统"}],
    "potential_ai_scenarios": [{"content": "智能客服", "evidence": None}],
    "deployment_requirements": ["数据不出内网"],
    "missing_information": ["每天咨询量"],
    "recommended_next_steps": ["安排需求确认会"],
    "risk_flags": ["预算未批"],
}
VALID_TEXT = json.dumps(VALID_ANALYSIS, ensure_ascii=False)
RECORD = "客户：我们是一家物流企业，每天有大量客服咨询，客服需要手动查询多个系统。"


def make_settings(**overrides) -> Settings:
    base = {
        "api_key": "test-key-must-not-leak",
        "base_url": "https://example.com/v1",
        "models": {"fast": "qwen-flash", "strong": "qwen-max"},
        "default_model": "fast",
        "temperature": 0.0,
        "max_tokens": 2000,
        "timeout_seconds": 5.0,
        "max_retries": 1,
        "retry_backoff_seconds": 0.0,
        "max_input_chars": 5000,
        "log_level": "WARNING",
    }
    base.update(overrides)
    return Settings(**base)


def result(content: str, *, model_alias: str = "fast", model: str = "qwen-flash") -> LLMResult:
    return LLMResult(
        content=content,
        model_alias=model_alias,
        model=model,
        usage=UsageInfo(prompt_tokens=10, completion_tokens=20, total_tokens=30),
        latency_ms=1,
    )


class FakeClient:
    """按顺序返回预设结果或抛出预设异常，并记录每次调用。"""

    def __init__(self, outcomes: list[LLMResult | Exception]):
        self.outcomes = list(outcomes)
        self.calls: list[dict] = []

    async def complete_json(self, *, model_alias, model, messages):
        self.calls.append(
            {"model_alias": model_alias, "model": model, "messages": messages}
        )
        item = self.outcomes.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def run(service: AnalysisService, *args, **kwargs):
    return asyncio.run(service.analyze(*args, **kwargs))


def test_success_returns_analysis_and_meta():
    service = AnalysisService(make_settings(), FakeClient([result(VALID_TEXT)]))
    outcome = run(service, RECORD, request_id="req-1")

    assert outcome.analysis.company_industry == "物流"
    assert outcome.meta.model_alias == "fast"
    assert outcome.meta.model == "qwen-flash"
    assert outcome.meta.attempts == 1
    assert outcome.meta.usage.total_tokens == 30
    assert outcome.meta.request_id == "req-1"
    assert outcome.meta.latency_ms >= 0


def test_model_can_be_switched_by_request():
    client = FakeClient([result(VALID_TEXT, model_alias="strong", model="qwen-max")])
    service = AnalysisService(make_settings(), client)

    outcome = run(service, RECORD, requested_model="strong")

    assert client.calls[0]["model_alias"] == "strong"
    assert client.calls[0]["model"] == "qwen-max"
    assert outcome.meta.model == "qwen-max"


def test_model_can_be_passed_as_raw_id():
    client = FakeClient([result(VALID_TEXT, model_alias="strong", model="qwen-max")])
    service = AnalysisService(make_settings(), client)

    outcome = run(service, RECORD, requested_model="qwen-max")

    assert outcome.meta.model_alias == "strong"
    assert client.calls[0]["model"] == "qwen-max"


def test_unknown_model_raises():
    service = AnalysisService(make_settings(), FakeClient([]))
    with pytest.raises(UnknownModelError):
        run(service, RECORD, requested_model="gpt-5")


def test_retry_on_retryable_error_then_success():
    client = FakeClient(
        [
            LLMError("超时", code="upstream_timeout", status_code=504, retryable=True),
            result(VALID_TEXT),
        ]
    )
    service = AnalysisService(make_settings(), client)

    outcome = run(service, RECORD)

    assert outcome.meta.attempts == 2
    assert len(client.calls) == 2


def test_non_retryable_error_fails_fast():
    client = FakeClient(
        [LLMError("鉴权失败", code="upstream_auth_failed", status_code=502, retryable=False)]
    )
    service = AnalysisService(make_settings(max_retries=3), client)

    with pytest.raises(LLMError):
        run(service, RECORD)
    assert len(client.calls) == 1


def test_retry_exhausted_raises_last_error():
    client = FakeClient(
        [
            LLMError("限流", code="upstream_rate_limited", status_code=429, retryable=True),
            LLMError("限流", code="upstream_rate_limited", status_code=429, retryable=True),
        ]
    )
    service = AnalysisService(make_settings(max_retries=1), client)

    with pytest.raises(LLMError) as exc:
        run(service, RECORD)
    assert exc.value.code == "upstream_rate_limited"
    assert len(client.calls) == 2


def test_empty_output_is_reported():
    service = AnalysisService(make_settings(max_retries=0), FakeClient([result("   ")]))
    with pytest.raises(OutputInvalidError) as exc:
        run(service, RECORD)
    assert exc.value.code == "empty_output"
    assert exc.value.status_code == 502


def test_invalid_json_is_reported():
    service = AnalysisService(
        make_settings(max_retries=0), FakeClient([result("客户是一家物流企业")])
    )
    with pytest.raises(OutputInvalidError) as exc:
        run(service, RECORD)
    assert exc.value.code == "json_parse_error"


def test_schema_violation_is_reported():
    broken = json.dumps({**VALID_ANALYSIS, "business_pains": "不是数组"}, ensure_ascii=False)
    service = AnalysisService(make_settings(max_retries=0), FakeClient([result(broken)]))
    with pytest.raises(OutputInvalidError) as exc:
        run(service, RECORD)
    assert exc.value.code == "schema_validation_error"


def test_invalid_output_retries_are_bounded():
    broken = json.dumps({**VALID_ANALYSIS, "budget": 100}, ensure_ascii=False)
    client = FakeClient([result(broken), result(broken)])
    service = AnalysisService(make_settings(max_retries=1), client)

    with pytest.raises(OutputInvalidError):
        run(service, RECORD)
    # 只允许 1 次重试，总共 2 次调用，不会无限重试
    assert len(client.calls) == 2


def test_invalid_output_then_valid_output_retries():
    broken = json.dumps({**VALID_ANALYSIS, "budget": 100}, ensure_ascii=False)
    client = FakeClient([result(broken), result(VALID_TEXT)])
    service = AnalysisService(make_settings(), client)

    outcome = run(service, RECORD)

    assert outcome.meta.attempts == 2
    # 两次调用都消耗了 token，用量需要累加
    assert outcome.meta.usage.total_tokens == 60


def test_markdown_fence_is_stripped():
    fenced = "```json\n" + VALID_TEXT + "\n```"
    service = AnalysisService(make_settings(), FakeClient([result(fenced)]))
    outcome = run(service, RECORD)
    assert outcome.analysis.company_industry == "物流"


def test_blank_record_rejected():
    service = AnalysisService(make_settings(), FakeClient([]))
    with pytest.raises(InputError):
        run(service, "   ")


def test_too_long_record_rejected():
    service = AnalysisService(make_settings(max_input_chars=20), FakeClient([]))
    with pytest.raises(InputError):
        run(service, "很长" * 50)


def test_messages_contain_record_and_schema():
    client = FakeClient([result(VALID_TEXT)])
    service = AnalysisService(make_settings(), client)
    run(service, RECORD)

    messages = client.calls[0]["messages"]
    assert messages[0]["role"] == "system"
    assert "JSON Schema" in messages[0]["content"]
    assert messages[1] == {"role": "user", "content": RECORD}


def test_parse_analysis_accepts_plain_json():
    analysis = parse_analysis(VALID_TEXT)
    assert analysis.risk_flags == ["预算未批"]
