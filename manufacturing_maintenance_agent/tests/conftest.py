"""测试全局配置：离线、模拟 RAG、独立 SQLite。"""

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="maint_test_"))
os.environ["RAG_MODE"] = "simulated"
os.environ["SQLITE_PATH"] = str(_TMP / "agent.db")
os.environ["EQUIPMENT_REGISTRY_PATH"] = str(ROOT / "data" / "equipment_registry.json")
os.environ["SIMULATED_DOCS_PATH"] = str(ROOT / "data" / "simulated_docs.json")

from app.config import get_settings

get_settings.cache_clear()

import pytest


@pytest.fixture(autouse=True)
def _clean_tickets():
    """每个测试前清空工单表，保证断言可复现。"""
    from app.storage.database import get_ticket_store

    store = get_ticket_store()
    with store._connect() as conn:
        conn.execute("DELETE FROM tickets")
        conn.commit()
    yield
