"""数据契约的单元测试：字段约束、嵌套校验、请求体限制。"""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from app.schemas import (
    AnalyzeRequest,
    EvidenceItem,
    SalesLeadAnalysis,
    UsageInfo,
)

VALID_PAYLOAD = {
    "company_industry": "物流",
    "company_background": None,
    "business_pains": [
        {"content": "客服需要手动查询多个系统", "evidence": "目前客服人员需要手动查询多个系统"}
    ],
    "potential_ai_scenarios": [{"content": "智能客服", "evidence": None}],
    "deployment_requirements": [],
    "missing_information": ["现有系统是否开放 API"],
    "recommended_next_steps": ["安排一次需求确认会"],
    "risk_flags": [],
}


def test_valid_payload_passes():
    analysis = SalesLeadAnalysis.model_validate(VALID_PAYLOAD)
    assert analysis.company_industry == "物流"
    assert isinstance(analysis.business_pains[0], EvidenceItem)
    assert analysis.business_pains[0].evidence == "目前客服人员需要手动查询多个系统"


def test_extra_field_rejected():
    payload = {**VALID_PAYLOAD, "budget": 100}
    with pytest.raises(ValidationError) as exc:
        SalesLeadAnalysis.model_validate(payload)
    assert "budget" in str(exc.value)


def test_missing_field_rejected():
    payload = {k: v for k, v in VALID_PAYLOAD.items() if k != "risk_flags"}
    with pytest.raises(ValidationError) as exc:
        SalesLeadAnalysis.model_validate(payload)
    assert "risk_flags" in str(exc.value)


def test_nested_item_requires_content():
    payload = {**VALID_PAYLOAD, "business_pains": [{"evidence": "只有依据"}]}
    with pytest.raises(ValidationError) as exc:
        SalesLeadAnalysis.model_validate(payload)
    assert "content" in str(exc.value)


def test_nested_item_forbids_extra_field():
    payload = {
        **VALID_PAYLOAD,
        "business_pains": [{"content": "痛点", "evidence": None, "confidence": 0.9}],
    }
    with pytest.raises(ValidationError):
        SalesLeadAnalysis.model_validate(payload)


def test_wrong_type_rejected():
    payload = {**VALID_PAYLOAD, "deployment_requirements": "内网部署"}
    with pytest.raises(ValidationError):
        SalesLeadAnalysis.model_validate(payload)


def test_schema_has_all_required_fields():
    schema = SalesLeadAnalysis.model_json_schema()
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {
        "company_industry",
        "company_background",
        "business_pains",
        "potential_ai_scenarios",
        "deployment_requirements",
        "missing_information",
        "recommended_next_steps",
        "risk_flags",
    }
    # 子模型被抽到 $defs 并复用
    assert "EvidenceItem" in schema["$defs"]


def test_schema_is_json_serializable():
    text = json.dumps(SalesLeadAnalysis.model_json_schema(), ensure_ascii=False)
    assert "company_industry" in text


def test_analyze_request_rejects_short_record():
    with pytest.raises(ValidationError):
        AnalyzeRequest(record="太短")


def test_analyze_request_model_is_optional():
    request = AnalyzeRequest(record="这是一段足够长的客户沟通记录内容")
    assert request.model is None


def test_analyze_request_forbids_extra_field():
    with pytest.raises(ValidationError):
        AnalyzeRequest(record="这是一段足够长的客户沟通记录内容", extra="x")


def test_usage_info_accumulates():
    usage = UsageInfo()
    usage.add(10, 5, 15)
    usage.add(20, 10, 30)
    assert (usage.prompt_tokens, usage.completion_tokens, usage.total_tokens) == (30, 15, 45)
