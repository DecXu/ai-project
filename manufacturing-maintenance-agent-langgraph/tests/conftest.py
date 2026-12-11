"""测试公共夹具：每个用例使用独立的临时业务库与 Checkpointer。"""

import pytest

from app.config import get_settings


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("BUSINESS_DB_PATH", str(tmp_path / "business.db"))
    monkeypatch.setenv("CHECKPOINT_DB_PATH", str(tmp_path / "checkpoints.db"))
    monkeypatch.setenv("RAG_MODE", "simulated")
    get_settings.cache_clear()

    from app.persistence import checkpointer, database

    checkpointer.reset_checkpointer()
    database._initialized.clear()
    yield
    get_settings.cache_clear()
    checkpointer.reset_checkpointer()
    database._initialized.clear()


class StatefulFakeModel:
    """按调用次数返回预设 AIMessage 的假模型，用于模拟工具调用循环。"""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = 0

    def invoke(self, messages):
        self.calls += 1
        if self._responses:
            return self._responses.pop(0)
        raise RuntimeError("StatefulFakeModel 的预设响应已用尽")


@pytest.fixture
def patch_draft_fallback(monkeypatch):
    """让结构化起草走启发式分支，避免测试触网调用真实模型。"""

    def _boom(*args, **kwargs):
        raise RuntimeError("no llm in test")

    monkeypatch.setattr(
        "app.graph.nodes.build_structured_model", _boom, raising=True
    )
    return _boom
