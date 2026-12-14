"""MCP 工具客户端：把独立 MCP 服务包装成同步可调用的工具后端。

业务图的节点是同步的（``graph.invoke``），而 MCP 官方客户端是异步的。这里的做法是
用一个后台线程运行独立的 event loop，保持一条到 MCP 服务的长连接
（``stdio`` 子进程或 ``streamable-http`` 网络连接），所有工具调用通过
``asyncio.run_coroutine_threadsafe`` 提交到该 loop 执行，从而对上层暴露一个
完全同步的 ``call_tool`` 接口。

连接在首次调用时惰性建立并复用；进程退出时自动关闭。
"""

import asyncio
import atexit
import json
import logging
import os
import threading
from typing import Any

from ..config import get_settings

logger = logging.getLogger(__name__)


class McpToolClient:
    """同步封装的 MCP 客户端，维护一条常驻会话。"""

    def __init__(self) -> None:
        self._settings = get_settings()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._session: Any = None
        self._stop_event: asyncio.Event | None = None
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._error: BaseException | None = None
        self._started = False

    # ------------------------------------------------------------------ #
    # 公共同步 API
    # ------------------------------------------------------------------ #
    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        """同步调用 MCP 服务上的工具，返回结构化结果（dict）。"""
        self._ensure_started()
        future = asyncio.run_coroutine_threadsafe(
            self._session.call_tool(name, arguments=arguments or {}),
            self._loop,
        )
        result = future.result(timeout=self._settings.mcp_timeout)
        return self._extract(result)

    def list_tool_names(self) -> list[str]:
        """列出 MCP 服务暴露的工具名，可用于连通性自检。"""
        self._ensure_started()
        future = asyncio.run_coroutine_threadsafe(
            self._session.list_tools(), self._loop
        )
        result = future.result(timeout=self._settings.mcp_timeout)
        return [tool.name for tool in result.tools]

    def close(self) -> None:
        """关闭长连接与后台线程（幂等）。"""
        if self._loop is not None and self._stop_event is not None:
            try:
                self._loop.call_soon_threadsafe(self._stop_event.set)
            except RuntimeError:
                return
            if self._thread is not None:
                self._thread.join(timeout=self._settings.mcp_timeout)
        self._started = False

    # ------------------------------------------------------------------ #
    # 启动 / 后台线程
    # ------------------------------------------------------------------ #
    def _ensure_started(self) -> None:
        with self._lock:
            if self._error is not None:
                raise RuntimeError(f"MCP 客户端不可用：{self._error}") from self._error
            if not self._started:
                self._started = True
                self._thread = threading.Thread(
                    target=self._run_loop, name="mcp-tool-client", daemon=True
                )
                self._thread.start()
        if not self._ready.wait(timeout=self._settings.mcp_timeout + 5):
            raise RuntimeError("MCP 客户端初始化超时")
        if self._error is not None:
            raise RuntimeError(f"MCP 客户端初始化失败：{self._error}") from self._error

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._main())
        except BaseException as exc:  # noqa: BLE001
            self._error = exc
            self._ready.set()
            logger.exception("MCP 客户端后台 loop 退出：%s", exc)
        finally:
            try:
                loop.close()
            except Exception:  # noqa: BLE001
                pass

    async def _main(self) -> None:
        from contextlib import AsyncExitStack

        self._stop_event = asyncio.Event()
        async with AsyncExitStack() as stack:
            session = await self._open_session(stack)
            await session.initialize()
            self._session = session
            self._ready.set()
            await self._stop_event.wait()

    async def _open_session(self, stack: "AsyncExitStack") -> Any:
        from mcp import ClientSession

        settings = self._settings
        if settings.mcp_transport == "http":
            from mcp.client.streamable_http import streamable_http_client

            streams = await stack.enter_async_context(
                streamable_http_client(settings.mcp_server_url)
            )
            read_stream, write_stream = streams[0], streams[1]
        else:
            from mcp.client.stdio import StdioServerParameters, stdio_client

            params = StdioServerParameters(
                command=settings.resolved_mcp_command,
                args=settings.resolved_mcp_server_args,
                cwd=str(settings.resolved_mcp_server_cwd),
                env=self._server_env(),
            )
            read_stream, write_stream = await stack.enter_async_context(
                stdio_client(params)
            )
        return await stack.enter_async_context(ClientSession(read_stream, write_stream))

    def _server_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env.setdefault("PYTHONUNBUFFERED", "1")
        # 关闭 FastMCP 横幅，避免污染 stdio 通道的日志输出
        env.setdefault("FASTMCP_SHOW_SERVER_BANNER", "false")
        # 把父进程的 RAG 配置透传给 MCP 子进程，保证两端检索后端一致
        settings = self._settings
        env["RAG_MODE"] = str(settings.rag_mode)
        env["RAG_BASE_URL"] = settings.rag_base_url
        env["RAG_TIMEOUT"] = str(settings.rag_timeout)
        env["RAG_SEARCH_CANDIDATE_K"] = str(settings.rag_search_candidate_k)
        env["RAG_USE_QUERY_REWRITE"] = "true" if settings.rag_use_query_rewrite else "false"
        # 允许 MCP_SERVER_ENV 显式覆盖
        env.update(settings.mcp_server_env_map)
        return env

    # ------------------------------------------------------------------ #
    # 结果解析
    # ------------------------------------------------------------------ #
    @staticmethod
    def _extract(result: Any) -> Any:
        if getattr(result, "is_error", False):
            raise RuntimeError(f"MCP 工具执行失败：{McpToolClient._text(result)}")
        structured = getattr(result, "structured_content", None)
        if structured is not None:
            return structured
        text = McpToolClient._text(result)
        if not text:
            return None
        try:
            return json.loads(text)
        except ValueError:
            return {"content": text}

    @staticmethod
    def _text(result: Any) -> str:
        parts: list[str] = []
        for block in getattr(result, "content", None) or []:
            text = getattr(block, "text", None)
            if text is not None:
                parts.append(str(text))
        return "".join(parts)


# --------------------------------------------------------------------------- #
# 进程内单例
# --------------------------------------------------------------------------- #
_client: McpToolClient | None = None
_client_lock = threading.Lock()


def get_mcp_client() -> McpToolClient:
    global _client
    with _client_lock:
        if _client is None:
            _client = McpToolClient()
            atexit.register(_client.close)
        return _client


def reset_mcp_client() -> None:
    """关闭并清空单例（测试 / 运行时切换后端时使用）。"""
    global _client
    with _client_lock:
        if _client is not None:
            _client.close()
        _client = None
