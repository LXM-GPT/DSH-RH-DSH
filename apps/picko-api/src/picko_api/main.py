import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api.v1 import auth, catalog, delivery, projects
from .config import settings
from .db import check_database
from .errors import AppError, app_error_handler, translate

app = FastAPI(
    title="DSH-RH / Picko 项目协作平台",
    version="0.1.0",
    description="Picko：用户、Provider、Agent 身份、项目、任务编排、工具、成果、治理与 DSH 记忆集成。",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:3001", "http://127.0.0.1:3001"],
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
    error = translate(exc)
    return JSONResponse(
        status_code=error.status_code,
        content={
            "error_code": error.error_code,
            "message": error.message,
            "constraint": error.constraint,
            "request_id": getattr(request.state, "request_id", None),
        },
    )


@app.get("/health", tags=["ops"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": "picko-api"}


@app.get("/ready", tags=["ops"])
def ready() -> dict[str, str]:
    check_database()
    return {"status": "ready"}


app.include_router(auth.router)
app.include_router(catalog.router)
app.include_router(projects.router)
app.include_router(delivery.router)


@app.get("/", include_in_schema=False)
def root() -> dict[str, str]:
    return {"service": "picko-api", "docs": "/docs", "environment": settings.environment}
