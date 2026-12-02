"""SQLite 工单存储测试。"""

from app.storage.database import TicketStore


def test_ticket_store_crud(tmp_path):
    store = TicketStore(tmp_path / "t.db")
    store.init_schema()

    ticket = store.create(
        equipment_id="VMC-01",
        title="主轴异响",
        fault_code="V101",
        suggested_actions=["LOTO", "检查主轴"],
        related_docs=["FC-001"],
        priority="high",
    )
    assert ticket["id"] == 1
    assert ticket["status"] == "draft"
    assert ticket["suggested_actions"] == ["LOTO", "检查主轴"]

    fetched = store.get(1)
    assert fetched is not None and fetched["title"] == "主轴异响"

    assert store.count() == 1
    assert len(store.list()) == 1


def test_ticket_store_empty_count(tmp_path):
    store = TicketStore(tmp_path / "empty.db")
    store.init_schema()
    assert store.count() == 0
    assert store.get(999) is None
