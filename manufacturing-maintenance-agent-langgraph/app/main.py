"""FastAPI 入口：装配咨询、任务、审批三组接口。"""

from fastapi import FastAPI

from .api import agent, approval, tasks
from .config import get_settings
from .persistence.checkpointer import get_checkpointer
from .persistence.database import ensure_schema


def create_app() -> FastAPI:
    settings = get_settings()
    settings.ensure_dirs()
    ensure_schema(settings)
    get_checkpointer(settings)  # 预热/初始化 Checkpointer 表

    app = FastAPI(title=settings.app_name, version=settings.app_version)
    app.include_router(agent.router)
    app.include_router(tasks.router)
    app.include_router(approval.router)
    return app


app = create_app()
