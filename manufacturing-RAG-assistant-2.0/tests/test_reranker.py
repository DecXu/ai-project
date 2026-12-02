"""Reranker 测试：用 monkeypatch 拦截 httpx，不访问网络。"""

import httpx

from app.services.reranker import RerankerClient


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("boom", request=None, response=None)

    def json(self):
        return self._payload


def make_client(monkeypatch, response, fail_open=True):
    captured = {}

    def fake_post(self, url, json=None, headers=None):
        captured["url"] = url
        captured["json"] = json
        captured["headers"] = headers
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(httpx.Client, "post", fake_post)
    client = RerankerClient(
        api_key="test-key",
        base_url="http://rerank.local",
        model="qwen3-rerank",
        fail_open=fail_open,
    )
    return client, captured


def test_rerank_parses_native_output(monkeypatch):
    payload = {"output": {"results": [{"index": 1, "relevance_score": 0.91}, {"index": 0, "relevance_score": 0.33}]}}
    client, captured = make_client(monkeypatch, FakeResponse(payload))

    result = client.rerank("问题", ["文档A", "文档B"], top_n=2)

    assert result.applied is True
    assert [hit.index for hit in result.hits] == [1, 0]
    assert result.hits[0].relevance_score == 0.91
    assert captured["url"] == "http://rerank.local"
    assert captured["json"]["input"]["query"] == "问题"
    assert captured["json"]["input"]["documents"] == ["文档A", "文档B"]
    assert captured["headers"]["Authorization"] == "Bearer test-key"


def test_rerank_parses_compatible_results(monkeypatch):
    payload = {"results": [{"index": 0, "relevance_score": 0.5}]}
    client, _ = make_client(monkeypatch, FakeResponse(payload))

    result = client.rerank("问题", ["文档A"])

    assert result.applied is True
    assert result.hits[0].index == 0


def test_rerank_fail_open_on_http_error(monkeypatch):
    client, _ = make_client(monkeypatch, FakeResponse({}, status_code=500))

    result = client.rerank("问题", ["文档A"])

    assert result.applied is False
    assert result.error


def test_rerank_without_api_key_skips(monkeypatch):
    client = RerankerClient(api_key="", base_url="http://rerank.local", fail_open=True)

    result = client.rerank("问题", ["文档A"])

    assert result.applied is False
    assert "API Key" in result.error


def test_rerank_empty_documents(monkeypatch):
    client = RerankerClient(api_key="k", base_url="http://rerank.local")

    result = client.rerank("问题", [])

    assert result.applied is False
    assert result.hits == []
