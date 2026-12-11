"""审计日志：记录关键业务动作（创建/审批/拒绝等），写入 audit_logs 表。"""

import json
import logging
from typing import Any

from ..config import Settings, get_settings
from ..persistence.database import get_connection

logger = logging.getLogger(__name__)


def record(
    action: str,
    target: str | None = None,
    actor: str = "system",
    detail: dict[str, Any] | None = None,
    settings: Settings | None = None,
) -> None:
    settings = settings or get_settings()
    try:
        with get_connection(settings) as conn:
            conn.execute(
                "INSERT INTO audit_logs(actor, action, target, detail) VALUES(?,?,?,?)",
                (
                    actor,
                    action,
                    target,
                    json.dumps(detail or {}, ensure_ascii=False, default=str),
                ),
            )
    except Exception as exc:  # noqa: BLE001
        # 审计失败不应中断主流程
        logger.warning("写审计日志失败：%s", exc)


def list_logs(limit: int = 100, settings: Settings | None = None) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    with get_connection(settings) as conn:
        rows = conn.execute(
            "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?",
            (max(1, min(limit, 500)),),
        ).fetchall()
    out = []
    for row in rows:
        data = dict(row)
        try:
            data["detail"] = json.loads(data.get("detail") or "{}")
        except (TypeError, ValueError):
            data["detail"] = {}
        out.append(data)
    return out
