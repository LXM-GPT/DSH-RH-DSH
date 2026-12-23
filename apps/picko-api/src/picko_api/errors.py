"""Picko 统一错误合同。"""

from fastapi import Request
from fastapi.responses import JSONResponse

ERROR_STATUS = {
    "UNAUTHENTICATED": 401,
    "NOT_AUTHORIZED": 403,
    "NOT_FOUND": 404,
    "CONFLICT": 409,
    "VALIDATION_FAILED": 422,
    "SERVICE_UNAVAILABLE": 503,
}


class AppError(Exception):
    def __init__(self, error_code: str, message: str, status_code: int | None = None,
                 constraint: str | None = None) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.status_code = status_code or ERROR_STATUS.get(error_code, 400)
        self.constraint = constraint


def error(code: str, message: str, constraint: str | None = None) -> AppError:
    return AppError(code, message, constraint=constraint)


def translate(exc: Exception) -> AppError:
    if isinstance(exc, AppError):
        return exc
    text = str(exc)
    if "duplicate key" in text.lower():
        return AppError("CONFLICT", "唯一约束冲突", constraint="UNIQUE-VIOLATION")
    return AppError("INTERNAL_ERROR", "服务内部错误", 500)


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error_code": exc.error_code,
            "message": exc.message,
            "constraint": exc.constraint,
            "request_id": getattr(request.state, "request_id", None),
        },
    )
