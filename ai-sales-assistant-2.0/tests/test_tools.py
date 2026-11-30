"""工具服务测试：不联网，校验注册表、参数解析与执行。"""

from __future__ import annotations

from app.services.tool_service import ToolService
from app.tools.registry import get_tool, list_tools


def test_registry_has_registered_tools():
    names = {t.name for t in list_tools()}
    assert "search_solution_catalog" in names
    assert "calculate_savings" in names


def test_get_tool_unknown_returns_none():
    assert get_tool("no_such_tool") is None


def test_call_tool_valid():
    tool_service = ToolService(max_rounds=5)
    exec_result = tool_service.call(
        "calculate_savings",
        '{"employees": 50, "hours_per_week": 20, "hourly_cost": 45, "reduction_rate": 0.6}',
    )
    assert exec_result.ok is True
    assert exec_result.result["annual_savings"] == 1404000.0


def test_call_tool_unregistered_rejected():
    tool_service = ToolService(max_rounds=5)
    exec_result = tool_service.call("rm -rf /", "{}")
    assert exec_result.ok is False
    assert "未注册" in exec_result.error


def test_call_tool_invalid_args_returned_to_model():
    tool_service = ToolService(max_rounds=5)
    # employees 缺失且类型不对，Pydantic 校验应失败
    exec_result = tool_service.call(
        "calculate_savings",
        '{"employees": "many", "hours_per_week": 20}',
    )
    assert exec_result.ok is False
    assert "参数校验未通过" in exec_result.error


def test_call_tool_search_catalog():
    tool_service = ToolService(max_rounds=5)
    exec_result = tool_service.call(
        "search_solution_catalog",
        '{"industry": "物流", "scenario": "客户咨询自动化"}',
    )
    assert exec_result.ok is True
    assert len(exec_result.result) >= 1
