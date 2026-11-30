"""FastAPI 入口：AI Sales Assistant 2.0。

接口：
- POST   /sessions                创建会话
- POST   /chat                    普通对话和工具调用
- POST   /chat/stream             流式对话（SSE 风格逐行 JSON 事件）
- GET    /sessions/{id}/messages  获取历史消息
- DELETE /sessions/{id}           删除会话

启动：uvicorn app.main:app --reload
文档：http://127.0.0.1:8000/docs
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from . import __version__
from .config import ConfigError, Settings, UnknownModelError, load_settings
from .llm_client import LLMClient, LLMError
from .logger import configure_logging, get_logger
from .schemas import (
    ChatRequest,
    ChatResponse,
    ErrorResponse,
    HealthResponse,
    Message,
    MessageListResponse,
    SessionCreateResponse,
    SessionDeleteResponse,
)
from .services.chat_service import ChatService
from .services.session_service import SessionService
from .services.tool_service import ToolService

logger = get_logger(__name__)

DESCRIPTION = """
企业 AI 销售助手 2.0：普通对话、多工具调用、会话管理、流式输出、Token 成本统计。

- 只允许调用注册表中的工具（search_solution_catalog、calculate_savings）
- 工具参数先解析、再用 Pydantic 校验，失败回传模型修正
- 工具调用轮数有限，避免无限循环
- 不执行系统命令或任意 Python 代码
"""


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_session_service(request: Request) -> SessionService:
    return request.app.state.session_service


def get_tool_service(request: Request) -> ToolService:
    return request.app.state.tool_service


def get_llm_client(request: Request) -> LLMClient:
    return request.app.state.llm_client


def get_chat_service(request: Request) -> ChatService:
    return request.app.state.chat_service


def _error_response(
    status_code: int, code: str, message: str, request_id: str
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=ErrorResponse(
            error=code, message=message, request_id=request_id
        ).model_dump(),
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.settings = load_settings()
    configure_logging(app.state.settings.log_level)
    app.state.session_service = SessionService(app.state.settings.session_db_path)
    app.state.tool_service = ToolService(max_rounds=app.state.settings.max_tool_rounds)
    app.state.llm_client = LLMClient(app.state.settings)
    app.state.chat_service = ChatService(
        settings=app.state.settings,
        session_service=app.state.session_service,
        tool_service=app.state.tool_service,
        llm_client=app.state.llm_client,
    )
    logger.info(
        "服务启动 version=%s default_model=%s models=%s max_tool_rounds=%s",
        __version__,
        app.state.settings.default_model,
        ",".join(app.state.settings.models),
        app.state.settings.max_tool_rounds,
    )
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="AI Sales Assistant 2.0",
        description=DESCRIPTION,
        version=__version__,
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def add_request_id(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    def _request_id(request: Request) -> str:
        return getattr(request.state, "request_id", "-")

    @app.exception_handler(UnknownModelError)
    async def handle_unknown_model(request: Request, exc: UnknownModelError):
        return _error_response(400, "unknown_model", str(exc), _request_id(request))

    @app.exception_handler(LLMError)
    async def handle_llm_error(request: Request, exc: LLMError):
        logger.error("request_id=%s 上游错误 code=%s", _request_id(request), exc.code)
        return _error_response(
            exc.status_code, exc.code, str(exc), _request_id(request)
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception):
        request_id = _request_id(request)
        logger.exception("request_id=%s 未预期错误", request_id)
        return _error_response(500, "internal_error", "服务内部错误", request_id)

    # ---------------------------------------------------------------- 健康与模型

    @app.get("/health", response_model=HealthResponse, summary="健康检查")
    async def health(request: Request) -> HealthResponse:
        settings: Settings = request.app.state.settings
        return HealthResponse(
            status="ok",
            version=__version__,
            default_model=settings.default_model,
            models=list(settings.models),
        )

    @app.get("/models", summary="可用模型与单价")
    async def models(request: Request):
        settings: Settings = request.app.state.settings
        return {
            "models": settings.describe_models(),
            "default_model": settings.default_model,
        }

    # ---------------------------------------------------------------- 会话

    @app.post(
        "/sessions",
        response_model=SessionCreateResponse,
        status_code=201,
        summary="创建会话",
    )
    async def create_session(
        request: Request,
        service: SessionService = Depends(get_session_service),  # noqa: B008
    ) -> SessionCreateResponse:
        created = service.create_session()
        return SessionCreateResponse(**created)

    @app.get(
        "/sessions/{session_id}/messages",
        response_model=MessageListResponse,
        summary="获取历史消息",
    )
    async def get_history(
        session_id: str,
        request: Request,
        service: SessionService = Depends(get_session_service),  # noqa: B008
        max_turns: int | None = None,
    ) -> MessageListResponse:
        if not service.session_exists(session_id):
            raise HTTPException(404, "会话不存在")
        messages = service.get_history(session_id, max_turns=max_turns)
        return MessageListResponse(
            session_id=session_id,
            count=len(messages),
            messages=[Message(**m) for m in messages],
        )

    @app.delete(
        "/sessions/{session_id}",
        response_model=SessionDeleteResponse,
        summary="删除会话",
    )
    async def delete_session(
        session_id: str,
        service: SessionService = Depends(get_session_service),  # noqa: B008
    ) -> SessionDeleteResponse:
        existed = service.clear_session(session_id)
        if not existed:
            raise HTTPException(404, "会话不存在")
        return SessionDeleteResponse(session_id=session_id, deleted=True)

    # ---------------------------------------------------------------- 对话

    @app.post(
        "/chat",
        response_model=ChatResponse,
        summary="普通对话和工具调用",
    )
    async def chat(
        payload: ChatRequest,
        request: Request,
        chat_service: ChatService = Depends(get_chat_service),  # noqa: B008
    ) -> ChatResponse:
        return await chat_service.chat(
            session_id=payload.session_id,
            message=payload.message,
            model=payload.model,
        )

    @app.post("/chat/stream", summary="流式对话")
    async def chat_stream(
        payload: ChatRequest,
        request: Request,
        chat_service: ChatService = Depends(get_chat_service),  # noqa: B008
    ):
        async def event_generator():
            async for line in chat_service.chat_stream(
                session_id=payload.session_id,
                message=payload.message,
                model=payload.model,
            ):
                yield f"{line}\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    return app


app = create_app()


if __name__ == "__main__":  # pragma: no cover
    try:
        import uvicorn

        _settings = load_settings()
    except ConfigError as exc:
        raise SystemExit(f"配置错误：{exc}") from exc
    uvicorn.run(app, host="127.0.0.1", port=8000)
