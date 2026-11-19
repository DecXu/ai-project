"""FastAPI 应用入口。"""

import logging

from fastapi import FastAPI

from .api.agent import router as agent_router
from .config import get_settings
from .schemas.agent import HealthResponse
from .storage.database import get_ticket_store
from .tools.registry import TOOL_SPECS


def _health() -> HealthResponse:
    settings = get_settings()
    store = get_ticket_store()
    return HealthResponse(
        status="ok",
        app=settings.app_name,
        version=settings.app_version,
        rag_mode=settings.rag_mode,
        tool_count=len(TOOL_SPECS),
        ticket_count=store.count(),
    )


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    settings.ensure_dirs()
    get_ticket_store()  # 初始化 SQLite 表

    app = FastAPI(title=settings.app_name, version=settings.app_version)
    app.include_router(agent_router)

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    def health_endpoint() -> HealthResponse:
        return _health()

    return app


app = create_app()
