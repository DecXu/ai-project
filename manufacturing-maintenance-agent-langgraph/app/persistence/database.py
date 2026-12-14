"""业务数据库：SQLite 连接管理与表结构初始化。

业务库与 LangGraph 的 Checkpointer 库分开存放：
- checkpoints.db 存执行现场（图状态），由 LangGraph 管理；
- business.db 存业务数据（任务/工单/审批/审计），由本模块管理。
"""

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..config import Settings, get_settings

_init_lock = threading.Lock()
_initialized: set[str] = set()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS session_memory (
    session_id    TEXT PRIMARY KEY,
    transcript    TEXT NOT NULL DEFAULT '[]',
    updated_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tasks (
    thread_id     TEXT PRIMARY KEY,
    session_id    TEXT,
    kind          TEXT NOT NULL DEFAULT 'consultation',
    status        TEXT NOT NULL DEFAULT 'created',
    question      TEXT DEFAULT '',
    equipment_id  TEXT,
    fault_code    TEXT,
    ticket_id     INTEGER,
    approval_id   INTEGER,
    user_id       TEXT DEFAULT 'anonymous',
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tickets (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id         TEXT,
    equipment_id      TEXT NOT NULL,
    fault_code        TEXT,
    title             TEXT NOT NULL,
    symptoms          TEXT DEFAULT '',
    suspected_cause   TEXT DEFAULT '',
    suggested_actions TEXT DEFAULT '[]',
    related_docs      TEXT DEFAULT '[]',
    priority          TEXT DEFAULT 'medium',
    status            TEXT NOT NULL DEFAULT 'draft',
    created_by        TEXT DEFAULT 'agent',
    created_at        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS approvals (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id     TEXT NOT NULL,
    ticket_id     INTEGER,
    status        TEXT NOT NULL DEFAULT 'pending',
    payload       TEXT DEFAULT '{}',
    requested_by  TEXT DEFAULT 'agent',
    decided_by    TEXT,
    reason        TEXT DEFAULT '',
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    decided_at    TEXT
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    actor      TEXT DEFAULT 'system',
    action     TEXT NOT NULL,
    target     TEXT,
    detail     TEXT DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def ensure_schema(settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    path = settings.resolved_business_db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    key = str(path)
    with _init_lock:
        if key in _initialized:
            return
        with _connect(path) as conn:
            conn.executescript(_SCHEMA)
            # 轻量迁移：为既有库补 session_id 列（CREATE TABLE IF NOT EXISTS 不会加列）
            cols = {row[1] for row in conn.execute("PRAGMA table_info(tasks)").fetchall()}
            if "session_id" not in cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN session_id TEXT")
        _initialized.add(key)


@contextmanager
def get_connection(settings: Settings | None = None) -> Iterator[sqlite3.Connection]:
    """获取业务库连接（上下文管理器，自动提交/回滚）。"""
    settings = settings or get_settings()
    ensure_schema(settings)
    conn = _connect(settings.resolved_business_db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
