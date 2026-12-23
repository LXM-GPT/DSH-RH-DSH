"""认证依赖：Bearer 访问令牌（会话 JWT / API Token）→ 当前主体。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from fastapi import Header, Request
from sqlalchemy import text

from . import security
from .db import session_scope
from .errors import error

API_TOKEN_PREFIX = "dsh_pat_"


@dataclass(frozen=True)
class CurrentPrincipal:
    principal_id: uuid.UUID
    scopes: tuple[str, ...]
    token_id: uuid.UUID
    client_label: str | None = None
    auth_kind: str = "session"


def _principal_state(principal_id: uuid.UUID) -> tuple[str | None, tuple[str, ...]]:
    with session_scope() as session:
        row = session.execute(
            text("SELECT status, scopes FROM dsh.principals WHERE principal_id = :p"),
            {"p": str(principal_id)},
        ).mappings().first()
    if not row:
        return None, ()
    return row["status"], tuple(row["scopes"] or ())


def _effective_scopes(
    token_scopes: tuple[str, ...], principal_scopes: tuple[str, ...]
) -> tuple[str, ...]:
    """令牌作用域与主体当前作用域取交集：主体收缩权限立即生效。"""
    allowed = set(principal_scopes)
    return tuple(scope for scope in token_scopes if scope in allowed)


def resolve_principal(authorization: str | None) -> CurrentPrincipal:
    """不依赖 FastAPI 依赖注入的令牌解析，REST 与 MCP 共用。"""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise error("UNAUTHENTICATED", "缺少 Bearer 访问令牌", "AUTH-REQUIRED")
    raw = authorization[len("Bearer ") :].strip()
    if not raw:
        raise error("UNAUTHENTICATED", "访问令牌为空", "AUTH-REQUIRED")

    if raw.startswith(API_TOKEN_PREFIX):
        digest = security.hash_token(raw)
        with session_scope() as session:
            row = session.execute(
                text("SELECT * FROM dsh.authenticate_api_token(:h)"),
                {"h": digest},
            ).mappings().first()
        if not row:
            raise error("UNAUTHENTICATED", "访问令牌无效、已撤销或已过期", "TOKEN-INVALID")
        status, principal_scopes = _principal_state(row["principal_id"])
        if status is None:
            raise error("UNAUTHENTICATED", "主体不存在", "PRINCIPAL-NOT-FOUND")
        if status != "ACTIVE":
            raise error("NOT_AUTHORIZED", "主体已被停用", "PRINCIPAL-DISABLED")
        return CurrentPrincipal(
            principal_id=row["principal_id"],
            scopes=_effective_scopes(tuple(row["scopes"] or ()), principal_scopes),
            token_id=row["token_id"],
            client_label=row["client_label"],
            auth_kind="api_token",
        )

    payload = security.decode_access_token(raw)
    status, principal_scopes = _principal_state(payload.principal_id)
    if status is None:
        raise error("UNAUTHENTICATED", "主体不存在", "PRINCIPAL-NOT-FOUND")
    if status != "ACTIVE":
        raise error("NOT_AUTHORIZED", "主体已被停用", "PRINCIPAL-DISABLED")
    return CurrentPrincipal(
        payload.principal_id,
        _effective_scopes(payload.scopes, principal_scopes),
        payload.token_id,
    )


def authenticate(request: Request, authorization: str | None = Header(default=None)) -> CurrentPrincipal:
    cached = getattr(request.state, "principal", None)
    if cached is not None:
        return cached
    principal = resolve_principal(authorization)
    request.state.principal = principal
    return principal


def require_scope(principal: CurrentPrincipal, scope: str) -> None:
    if scope not in principal.scopes:
        raise error("NOT_AUTHORIZED", f"缺少作用域 {scope}", "SCOPE-MISSING")


def require_any_scope(principal: CurrentPrincipal, *scopes: str) -> None:
    if not any(s in principal.scopes for s in scopes):
        raise error("NOT_AUTHORIZED", "缺少所需作用域", "SCOPE-MISSING")
