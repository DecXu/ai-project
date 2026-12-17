"""FastAPI 入口：装配咨询、任务、审批、工具四组接口。"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from .api import agent, approval, tasks, tools
from .config import get_settings
from .persistence.checkpointer import get_checkpointer
from .persistence.database import ensure_schema


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    # 应用关闭：释放 MCP 客户端长连接与后台线程、RAG HTTP 连接池
    from .services.rag_client import reset_rag_client
    from .tools.mcp_client import reset_mcp_client

    reset_mcp_client()
    reset_rag_client()


def create_app() -> FastAPI:
    settings = get_settings()
    settings.ensure_dirs()
    ensure_schema(settings)
    get_checkpointer(settings)  # 预热/初始化 Checkpointer 表

    app = FastAPI(
        title=settings.app_name, version=settings.app_version, lifespan=lifespan
    )
    app.include_router(agent.router)
    app.include_router(tasks.router)
    app.include_router(approval.router)
    app.include_router(tools.router)
    return app


app = create_app()

