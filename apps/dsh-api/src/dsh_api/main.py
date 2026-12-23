import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from .api.v1 import (
    agents,
    audit,
    auth,
    canvas,
    collections,
    deletion,
    graph,
    memory,
    permissions,
    retrieval,
    spaces,
    timeline,
    webhooks,
)
from .authz import authorize_request
from .config import settings
from .db import admin_scope, check_database
from .deps import authenticate
from .errors import AppError, app_error_handler, translate
from .mcp import server as mcp_server
from .services import lifecycle

logger = logging.getLogger("dsh_api")


def _run_lifecycle_tick() -> None:
    try:
        with admin_scope() as session:
            result = lifecycle.expire_due_global(session)
        if result["expired"]:
            logger.info("lifecycle archived %s expired objects", result["expired"])
    except Exception:  # noqa: BLE001 - 后台任务失败不能影响主服务
        logger.exception("lifecycle scheduler tick failed")


async def _lifecycle_loop(interval_seconds: int) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        await asyncio.to_thread(_run_lifecycle_tick)


@asynccontextmanager
async def lifespan(_: FastAPI):
    task = None
    if settings.dsh_lifecycle_interval_seconds > 0:
        task = asyncio.create_task(
            _lifecycle_loop(settings.dsh_lifecycle_interval_seconds)
        )
    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass


app = FastAPI(
    title="DSH-RH / DSH 记忆基础设施",
    version="0.1.0",
    description="DSH 统一记忆基础设施：身份、空间、记忆对象、权限、溯源、检索、删除与审计。",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:3001", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request.state.request_id = str(uuid.uuid4())
    response = await call_next(request)
    response.headers["X-Request-Id"] = request.state.request_id
    return response


app.add_exception_handler(AppError, app_error_handler)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    logger.exception(
        "unhandled error request_id=%s method=%s path=%s",
        request_id,
        request.method,
        request.url.path,
    )
    error = translate(exc)
    return JSONResponse(
        status_code=error.status_code,
        content={
            "error_code": error.error_code,
            "message": error.message,
            "constraint": error.constraint,
            "retryable": error.retryable,
            "request_id": request_id,
        },
    )


@app.get("/health", tags=["ops"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": "dsh-api"}


@app.get("/ready", tags=["ops"])
def ready() -> dict[str, str]:
    check_database()
    return {"status": "ready"}


def _jsonrpc_auth_error(exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": exc.message}},
        headers={"WWW-Authenticate": 'Bearer realm="dsh-rh"'},
    )


@app.api_route("/mcp", methods=["POST", "GET", "DELETE"], tags=["mcp"], include_in_schema=False)
async def mcp(request: Request) -> Response:
    """MCP Streamable HTTP 端点：每个请求独立鉴权，无状态服务。"""
    if request.method != "POST":
        # 不提供独立 SSE 流；客户端应使用 POST 携带 JSON-RPC
        return JSONResponse(
            status_code=405,
            content={"error": "method not allowed"},
            headers={"Allow": "POST"},
        )
    try:
        principal = authenticate(request, request.headers.get("authorization"))
    except AppError as exc:
        return _jsonrpc_auth_error(exc)
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
        )
    result = mcp_server.handle(payload, principal)
    if result.status_code == 202 or result.body is None:
        return Response(status_code=202)
    accept = request.headers.get("accept", "")
    if "text/event-stream" in accept and "application/json" not in accept:
        messages = result.body if isinstance(result.body, list) else [result.body]
        body = "".join(
            f"event: message\ndata: {json.dumps(message, ensure_ascii=False, default=str)}\n\n"
            for message in messages
        )
        return Response(content=body, media_type="text/event-stream")
    return JSONResponse(result.body, status_code=200)


for module in (
    auth,
    spaces,
    memory,
    permissions,
    retrieval,
    graph,
    timeline,
    canvas,
    agents,
    collections,
    webhooks,
    deletion,
    audit,
):
    app.include_router(module.router, dependencies=[Depends(authorize_request)])


@app.get("/", include_in_schema=False)
def root() -> dict[str, str]:
    return {
        "service": "dsh-api",
        "docs": "/docs",
        "mcp": "/mcp",
        "environment": settings.environment,
    }
