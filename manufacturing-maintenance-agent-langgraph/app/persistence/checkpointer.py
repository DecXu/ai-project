"""LangGraph Checkpointer 管理：为图提供"保存执行现场 / 暂停 / 恢复"的存储。

使用 SqliteSaver 持久化图状态（含消息、审批现场等），进程重启后可继续恢复执行。
"""

import sqlite3
import threading
from pathlib import Path

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite import SqliteSaver

from ..config import Settings, get_settings

_lock = threading.Lock()
_saver: SqliteSaver | None = None
_conn: sqlite3.Connection | None = None
_path: Path | None = None


def get_checkpointer(settings: Settings | None = None) -> BaseCheckpointSaver:
    """返回进程内共享的 SqliteSaver 单例。"""
    global _saver, _conn, _path
    settings = settings or get_settings()
    target = settings.resolved_checkpoint_db_path
    with _lock:
        if _saver is not None and _path == target:
            return _saver
        if _conn is not None and _path != target:
            try:
                _conn.close()
            except Exception:  # noqa: BLE001
                pass
        target.parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(target, timeout=15, check_same_thread=False)
        # 并发缓解：WAL 允许读写并行，busy_timeout 重试而非立刻报 "database is locked"
        _conn.execute("PRAGMA journal_mode=WAL;")
        _conn.execute("PRAGMA busy_timeout=5000;")
        _saver = SqliteSaver(_conn)
        _saver.setup()
        _path = target
        return _saver


def reset_checkpointer() -> None:
    """用于测试：释放当前缓存，便于切换到临时库。"""
    global _saver, _conn, _path
    with _lock:
        if _conn is not None:
            try:
                _conn.close()
            except Exception:  # noqa: BLE001
                pass
        _saver = None
        _conn = None
        _path = None
