"""RAG 适配层 HTTP 后端测试（假 http 客户端，无网络）。"""

from app.services.rag_client import RagClient

from app.config import Settings


class FakeResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


class FakeHttpClient:
    def __init__(self, data=None, error=None):
        self.data = data
        self.error = error
        self.calls = []

    def post(self, url, json=None):
        self.calls.append((url, json))
        if self.error is not None:
            raise self.error
        return FakeResponse(self.data)


SAMPLE_ITEMS = [
    {
        "id": 1,
        "doc_id": "FC-001",
        "equipment_id": "VMC-01",
        "document_id": "FC-001_故障代码说明",
        "source": "FC-001.pdf",
        "page": 1,
        "content": "V101 主轴驱动过载报警的完整说明……",
        "score": 0.4,
        "rerank_score": 0.9,
    },
    {
        "id": 2,
        "doc_id": "FC-003",
        "equipment_id": "AC-01",
        "document_id": "FC-003_空压机故障代码",
        "source": "FC-003.pdf",
        "page": 1,
        "content": "A301 排气温度过高",
        "score": 0.5,
        "rerank_score": 0.7,
    },
    {
        "id": 3,
        "doc_id": "OP-001",
        "equipment_id": "VMC-01",
        "document_id": "OP-001_操作手册",
        "source": "OP-001.pdf",
        "page": 3,
        "content": "开机检查与安全操作……",
        "score": 0.3,
    },
]


def test_finalize_http_maps_and_filters_by_equipment():
    settings = Settings(rag_mode="http")
    client = RagClient(settings, http_client=FakeHttpClient())

    results = client._finalize_http(SAMPLE_ITEMS, "VMC-01 V101 报警", 5, None, None)
    doc_ids = [item["doc_id"] for item in results]
    # 跨设备（AC-01）被过滤；rerank 分数优先
    assert doc_ids == ["FC-001", "OP-001"]
    assert results[0]["score"] == 0.9
    assert results[0]["is_simulated"] is False


def test_finalize_http_filters_by_doc_type():
    settings = Settings(rag_mode="http")
    client = RagClient(settings, http_client=FakeHttpClient())

    results = client._finalize_http(SAMPLE_ITEMS, "VMC-01 V101", 5, "fault_code", None)
    assert [item["doc_id"] for item in results] == ["FC-001"]
    assert results[0]["doc_type"] == "fault_code"


def test_search_http_calls_retrieve_endpoint_and_maps():
    settings = Settings(rag_mode="http", rag_search_candidate_k=20)
    fake = FakeHttpClient(data={"results": SAMPLE_ITEMS})
    client = RagClient(settings, http_client=fake)

    results = client.search("VMC-01 V101", top_k=5)

    assert fake.calls, "应调用 HTTP 后端"
    url, payload = fake.calls[0]
    assert url.endswith("/rag/retrieve")
    assert payload["top_k"] == 20  # 用候选数召回再过滤
    assert payload["use_rerank"] is True
    assert {item["doc_id"] for item in results} == {"FC-001", "OP-001"}
    assert all(item["is_simulated"] is False for item in results)


def test_auto_falls_back_to_simulated_when_http_and_inprocess_fail(tmp_path):
    settings = Settings(
        rag_mode="auto",
        rag_base_url="http://127.0.0.1:1",
        rag_project_root=tmp_path / "no_such_project",
    )
    fake = FakeHttpClient(error=ConnectionError("connection refused"))
    client = RagClient(settings, http_client=fake)

    results = client.search(
        "VMC-01 V101 报警 维修 验收 挂牌上锁 操作手册 维修手册", top_k=5
    )

    assert results, "http 与进程内都失败时应回退到模拟"
    assert all(item["is_simulated"] is True for item in results)
    assert {"FC-001", "MT-001", "OP-001", "SOP-M01", "SOP-M04"} <= {
        item["doc_id"] for item in results
    }
