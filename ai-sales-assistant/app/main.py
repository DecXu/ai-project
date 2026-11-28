"""FastAPI 入口：暴露 /analyze 等接口，供其他系统调用。

启动：uvicorn app.main:app --reload
文档：http://127.0.0.1:8000/docs
"""

from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from . import __version__
from .config import ConfigError, Settings, UnknownModelError, configure_logging, load_settings
from .llm_client import LLMError
from .schemas import (
    AnalyzeRequest,
    AnalyzeResponse,
    ErrorResponse,
    HealthResponse,
    ModelInfo,
    ModelsResponse,
)
from .service import AnalysisService, InputError, ServiceError

logger = logging.getLogger(__name__)

DESCRIPTION = """
把客户沟通记录转换成结构化的销售线索分析结果。

- 支持通过请求参数切换模型（别名或模型 ID，见 `GET /models`）
- 响应中包含模型名称、耗时和 token 用量，便于计费与观测
- 对超时、限流、服务端错误做有限次数重试
"""


def get_service(request: Request) -> AnalysisService:
    """从应用状态取服务实例，测试时可直接替换 app.state.service。"""
    return request.app.state.service


def _error_response(status_code: int, code: str, message: str, request_id: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=ErrorResponse(error=code, message=message, request_id=request_id).model_dump(),
    )


def create_app(
    service: AnalysisService | None = None, settings: Settings | None = None
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # 测试可以预先注入 service/settings，跳过真实配置加载
        if getattr(app.state, "settings", None) is None: #app.state 绑定在 FastAPI 应用实例上，整个应用生命周期内共享同一份，跨所有请求存在。
            app.state.settings = load_settings()
            configure_logging(app.state.settings)
        if getattr(app.state, "service", None) is None:
            app.state.service = AnalysisService(app.state.settings)
        # 只记录模型信息，绝不记录 api_key
        logger.info(
            "服务启动 version=%s default_model=%s models=%s",
            __version__,
            app.state.settings.default_model,
            ",".join(app.state.settings.models),
        )
        yield

    app = FastAPI(
        title="AI Sales Assistant",
        description=DESCRIPTION,
        version=__version__,
        lifespan=lifespan, #管理整个应用从“启动前”到“关闭后”的初始化与清理工作
    )
    if service is not None:
        app.state.service = service
    if settings is not None:
        app.state.settings = settings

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

    @app.exception_handler(InputError)
    async def handle_input_error(request: Request, exc: InputError):
        return _error_response(exc.status_code, exc.code, str(exc), _request_id(request))

    @app.exception_handler(ServiceError)
    async def handle_service_error(request: Request, exc: ServiceError):
        return _error_response(exc.status_code, exc.code, str(exc), _request_id(request))

    @app.exception_handler(LLMError)
    async def handle_llm_error(request: Request, exc: LLMError):
        logger.error("request_id=%s 上游错误 code=%s", _request_id(request), exc.code)
        return _error_response(exc.status_code, exc.code, str(exc), _request_id(request))

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception):
        request_id = _request_id(request)
        logger.exception("request_id=%s 未预期错误", request_id)
        return _error_response(500, "internal_error", "服务内部错误", request_id)

    @app.get("/health", response_model=HealthResponse, summary="健康检查")
    async def health(request: Request) -> HealthResponse:
        settings: Settings = request.app.state.settings
        return HealthResponse(
            status="ok",
            version=__version__,
            default_model=settings.default_model,
            models=list(settings.models),
        )

    @app.get("/models", response_model=ModelsResponse, summary="可用模型列表")
    async def models(request: Request) -> ModelsResponse:
        settings: Settings = request.app.state.settings
        return ModelsResponse(
            models=[ModelInfo(**item) for item in settings.describe_models()],
            default_model=settings.default_model,
        )

    @app.post(
        "/analyze",
        response_model=AnalyzeResponse,
        summary="分析客户沟通记录",
        responses={
            400: {"model": ErrorResponse, "description": "未知模型"},
            422: {"model": ErrorResponse, "description": "输入不合法"},
            429: {"model": ErrorResponse, "description": "上游限流"},
            502: {"model": ErrorResponse, "description": "模型输出不可用或上游错误"},
            504: {"model": ErrorResponse, "description": "上游超时"},
        },
    )
    async def analyze(
        payload: AnalyzeRequest,
        request: Request,
        service: AnalysisService = Depends(get_service),
    ) -> AnalyzeResponse:
        outcome = await service.analyze(
            record=payload.record,
            requested_model=payload.model,
            request_id=_request_id(request),
        )
        return AnalyzeResponse(analysis=outcome.analysis, meta=outcome.meta)

    return app


app = create_app()


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    try:
        _settings = load_settings()
    except ConfigError as exc:
        raise SystemExit(f"配置错误：{exc}") from exc
    uvicorn.run(app, host="127.0.0.1", port=8000)
