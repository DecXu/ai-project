"""API 层测试：用 FastAPI TestClient 校验状态码、响应结构与错误映射。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, UnknownModelError
from app.llm_client import LLMError
from app.main import create_app
from app.schemas import EvidenceItem, ResponseMeta, SalesLeadAnalysis, UsageInfo
from app.service import AnalysisOutcome, OutputInvalidError

API_KEY = "test-key-must-not-leak"
RECORD = "客户：我们是一家物流企业，每天有大量客服咨询，客服需要手动查询多个系统。"


def make_settings(**overrides) -> Settings:
    base = {
        "api_key": API_KEY,
        "base_url": "https://example.com/v1",
        "models": {"fast": "qwen-flash", "strong": "qwen-max"},
        "default_model": "fast",
        "max_retries": 1,
        "retry_backoff_seconds": 0.0,
        "log_level": "WARNING",
    }
    base.update(overrides)
    return Settings(**base)


def make_outcome(request_id: str = "-") -> AnalysisOutcome:
    analysis = SalesLeadAnalysis(
        company_industry="物流",
        company_background=None,
        business_pains=[EvidenceItem(content="客服手动查多系统", evidence="客服需要手动查询多个系统")],
        potential_ai_scenarios=[EvidenceItem(content="智能客服", evidence=None)],
        deployment_requirements=[],
        missing_information=["每天咨询量"],
        recommended_next_steps=["安排需求确认会"],
        risk_flags=[],
    )
    return AnalysisOutcome(
        analysis=analysis,
        meta=ResponseMeta(
            model_alias="fast",
            model="qwen-flash",
            latency_ms=123,
            usage=UsageInfo(prompt_tokens=10, completion_tokens=20, total_tokens=30),
            attempts=1,
            request_id=request_id,
        ),
    )


class FakeService:
    def __init__(self, outcome: AnalysisOutcome | None = None, error: Exception | None = None):
        self.outcome = outcome or make_outcome()
        self.error = error
        self.calls: list[dict] = []

    async def analyze(self, record: str, requested_model=None, request_id: str = "-"):
        self.calls.append(
            {"record": record, "requested_model": requested_model, "request_id": request_id}
        )
        if self.error is not None:
            raise self.error
        return self.outcome


@pytest.fixture
def make_client():
    def _make(service: FakeService | None = None) -> TestClient:
        app = create_app(service=service or FakeService(), settings=make_settings())
        # 关闭异常透传，模拟真实服务器的行为：异常由 handler 转成 JSON 响应
        return TestClient(app, raise_server_exceptions=False)

    return _make


def test_health(make_client):
    with make_client() as client:
        response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["default_model"] == "fast"
    assert body["models"] == ["fast", "strong"]


def test_models_endpoint(make_client):
    with make_client() as client:
        response = client.get("/models")

    assert response.status_code == 200
    body = response.json()
    assert body["default_model"] == "fast"
    assert {item["alias"] for item in body["models"]} == {"fast", "strong"}


def test_analyze_success(make_client):
    with make_client() as client:
        response = client.post("/analyze", json={"record": RECORD, "model": "strong"})

    assert response.status_code == 200
    body = response.json()
    assert body["analysis"]["company_industry"] == "物流"
    assert body["meta"]["model"] == "qwen-flash"
    assert body["meta"]["usage"]["total_tokens"] == 30
    assert body["meta"]["attempts"] == 1


def test_analyze_passes_model_and_request_id(make_client):
    service = FakeService()
    with make_client(service) as client:
        client.post(
            "/analyze",
            json={"record": RECORD, "model": "strong"},
            headers={"X-Request-ID": "trace-abc"},
        )

    assert service.calls[0]["requested_model"] == "strong"
    assert service.calls[0]["request_id"] == "trace-abc"


def test_request_id_returned_in_header(make_client):
    with make_client() as client:
        response = client.get("/health", headers={"X-Request-ID": "trace-xyz"})

    assert response.headers["X-Request-ID"] == "trace-xyz"


def test_short_record_returns_422(make_client):
    with make_client() as client:
        response = client.post("/analyze", json={"record": "太短"})

    assert response.status_code == 422


def test_unknown_model_returns_400(make_client):
    with make_client(FakeService(error=UnknownModelError("未知模型「x」"))) as client:
        response = client.post("/analyze", json={"record": RECORD})

    assert response.status_code == 400
    assert response.json()["error"] == "unknown_model"


def test_invalid_output_returns_502(make_client):
    error = OutputInvalidError("模型输出不符合 Schema", code="schema_validation_error", status_code=502)
    with make_client(FakeService(error=error)) as client:
        response = client.post("/analyze", json={"record": RECORD})

    assert response.status_code == 502
    assert response.json()["error"] == "schema_validation_error"


def test_timeout_returns_504(make_client):
    error = LLMError("调用模型超时", code="upstream_timeout", status_code=504, retryable=True)
    with make_client(FakeService(error=error)) as client:
        response = client.post("/analyze", json={"record": RECORD})

    assert response.status_code == 504
    assert response.json()["error"] == "upstream_timeout"


def test_rate_limit_returns_429(make_client):
    error = LLMError("上游限流", code="upstream_rate_limited", status_code=429, retryable=True)
    with make_client(FakeService(error=error)) as client:
        response = client.post("/analyze", json={"record": RECORD})

    assert response.status_code == 429


def test_unexpected_error_returns_500(make_client):
    with make_client(FakeService(error=RuntimeError("boom"))) as client:
        response = client.post("/analyze", json={"record": RECORD})

    assert response.status_code == 500
    assert response.json()["error"] == "internal_error"


def test_api_key_never_leaks_in_response(make_client):
    error = LLMError("鉴权失败", code="upstream_auth_failed", status_code=502, retryable=False)
    with make_client(FakeService(error=error)) as client:
        response = client.post("/analyze", json={"record": RECORD})

    assert API_KEY not in response.text


def test_openapi_schema_available(make_client):
    with make_client() as client:
        response = client.get("/openapi.json")

    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/analyze" in paths
    assert "/health" in paths
