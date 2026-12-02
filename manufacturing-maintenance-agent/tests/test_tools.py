"""四个工具与注册表的行为测试（模拟 RAG，无网络）。"""

from app.tools.registry import execute_tool


def test_get_equipment_profile_known():
    result = execute_tool("get_equipment_profile", {"equipment_id": "VMC-01"})
    assert result["success"] is True
    assert result["data"]["name"] == "数控立式加工中心"
    assert "FC-001" in result["data"]["related_docs"]


def test_get_equipment_profile_unknown():
    result = execute_tool("get_equipment_profile", {"equipment_id": "NOPE-99"})
    assert result["success"] is False


def test_lookup_fault_code_returns_fc001():
    result = execute_tool(
        "lookup_fault_code", {"equipment_id": "VMC-01", "fault_code": "V101"}
    )
    assert result["success"] is True
    assert result["results"][0]["doc_id"] == "FC-001"
    assert result["results"][0]["is_simulated"] is True
    assert "V101" in result["results"][0]["content"]


def test_lookup_fault_code_unknown_device_returns_no_info():
    result = execute_tool(
        "lookup_fault_code", {"equipment_id": "VMC-99", "fault_code": "X999"}
    )
    assert result["success"] is False
    assert result["results"] == []


def test_lookup_fault_code_unknown_code_returns_no_info():
    # 设备存在，但故障码不在证据中 → 不得误召回 FC-001
    result = execute_tool(
        "lookup_fault_code", {"equipment_id": "VMC-01", "fault_code": "X999"}
    )
    assert result["success"] is False
    assert result["results"] == []


def test_search_maintenance_docs_scenario_covers_expected_docs():
    result = execute_tool(
        "search_maintenance_docs",
        {
            "query": "VMC-01 V101 报警 维修 验收 挂牌上锁 操作手册 维修手册",
            "top_k": 5,
        },
    )
    assert result["success"] is True
    doc_ids = {item["doc_id"] for item in result["results"]}
    assert {"FC-001", "OP-001", "MT-001", "SOP-M01", "SOP-M04"} <= doc_ids


def test_search_maintenance_docs_doc_type_filter():
    result = execute_tool(
        "search_maintenance_docs",
        {"query": "VMC-01 挂牌上锁 验收", "doc_type": "sop", "top_k": 5},
    )
    assert result["success"] is True
    assert all(item["doc_type"] == "sop" for item in result["results"])


def test_create_ticket_draft_persists():
    result = execute_tool(
        "create_maintenance_ticket_draft",
        {
            "equipment_id": "VMC-01",
            "title": "V101 主轴过载维修",
            "fault_code": "V101",
            "suggested_actions": ["执行 LOTO", "测量主轴电流"],
            "related_docs": ["FC-001", "MT-001"],
            "priority": "high",
        },
    )
    assert result["success"] is True
    ticket = result["ticket"]
    assert ticket["id"] >= 1
    assert ticket["priority"] == "high"
    assert ticket["suggested_actions"] == ["执行 LOTO", "测量主轴电流"]

    from app.storage.database import get_ticket_store

    assert get_ticket_store().count() == 1


def test_unknown_tool_returns_error():
    result = execute_tool("drop_database", {})
    assert result["success"] is False
    assert "未授权" in result["error"]


def test_invalid_arguments_return_details():
    result = execute_tool(
        "lookup_fault_code", {"equipment_id": "VMC-01"}
    )  # 缺 fault_code
    assert result["success"] is False
    assert result["details"]
