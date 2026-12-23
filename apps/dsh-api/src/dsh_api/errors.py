"""统一错误合同：所有业务错误都翻译为稳定 error_code。"""

from fastapi import Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    def __init__(
        self,
        error_code: str,
        message: str,
        status_code: int = 400,
        constraint: str | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.status_code = status_code
        self.constraint = constraint
        self.retryable = retryable


ERROR_STATUS = {
    "UNAUTHENTICATED": 401,
    "NOT_AUTHORIZED": 403,
    "NOT_FOUND": 404,
    "CONFLICT": 409,
    "VALIDATION_FAILED": 422,
    "RATE_LIMITED": 429,
    "SERVICE_UNAVAILABLE": 503,
}


def error(code: str, message: str, constraint: str | None = None) -> AppError:
    return AppError(code, message, ERROR_STATUS.get(code, 400), constraint)


def translate(exc: Exception) -> AppError:
    if isinstance(exc, AppError):
        return exc
    text = str(exc)
    if "not active" in text:
        return AppError("CONFLICT", "目标空间已归档或不可写", 409, "SPACE-NOT-ACTIVE")
    if "IDEMPOTENCY_CONFLICT" in text:
        return AppError("CONFLICT", "幂等键已用于不同请求", 409, "IDEMPOTENCY-CONFLICT")
    if "CANNOT_ACCESS" in text:
        return AppError("NOT_AUTHORIZED", "当前主体无权访问该记忆对象", 403, "POLICY-DENIED")
    if "SPACE_FORBIDDEN" in text:
        return AppError("NOT_AUTHORIZED", "当前主体不是该空间成员", 403, "SPACE-FORBIDDEN")
    if "INVALID_STATE" in text:
        return AppError("CONFLICT", "当前状态不允许该操作", 409, "STATE-CONFLICT")
    if "duplicate key" in text.lower():
        return AppError("CONFLICT", "唯一约束冲突", 409, "UNIQUE-VIOLATION")
    return AppError("INTERNAL_ERROR", "服务内部错误", 500)


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error_code": exc.error_code,
            "message": exc.message,
            "constraint": exc.constraint,
            "retryable": exc.retryable,
            "request_id": getattr(request.state, "request_id", None),
        },
    )
