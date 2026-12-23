"""凭据、令牌与作用域。"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from .config import settings
from .errors import error

_hasher = PasswordHasher()

SCOPE_MEMORY_READ = "memory:read"
SCOPE_MEMORY_WRITE = "memory:write"
SCOPE_MEMORY_ADMIN = "memory:admin"
SCOPE_AUDIT_READ = "audit:read"
SCOPE_AGENT_INVOKE = "agent:invoke"

ALL_SCOPES = (
    SCOPE_MEMORY_READ,
    SCOPE_MEMORY_WRITE,
    SCOPE_MEMORY_ADMIN,
    SCOPE_AUDIT_READ,
    SCOPE_AGENT_INVOKE,
)


def normalize_scopes(scopes: list[str] | None, fallback: list[str] | tuple[str, ...]) -> list[str]:
    """校验作用域名称并去重；None 使用默认值，未知名称直接拒绝。"""
    if scopes is None:
        return list(fallback)
    unknown = sorted(set(scopes) - set(ALL_SCOPES))
    if unknown:
        raise error(
            "VALIDATION_FAILED",
            f"未知作用域：{', '.join(unknown)}",
            "SCOPE-UNKNOWN",
        )
    return [scope for scope in ALL_SCOPES if scope in scopes]


def assert_scope_subset(scopes: list[str] | tuple[str, ...], allowed: list[str] | tuple[str, ...]) -> None:
    missing = sorted(set(scopes) - set(allowed))
    if missing:
        raise error(
            "NOT_AUTHORIZED",
            f"不能授予超出自身权限的作用域：{', '.join(missing)}",
            "SCOPE-ESCALATION",
        )


@dataclass(frozen=True)
class TokenPayload:
    principal_id: uuid.UUID
    scopes: tuple[str, ...]
    token_id: uuid.UUID
    expires_at: datetime


def hash_password(password: str) -> str:
    if len(password) < 8:
        raise error("VALIDATION_FAILED", "口令长度至少 8 位", "PASSWORD-TOO-SHORT")
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def issue_access_token(
    principal_id: uuid.UUID,
    scopes: tuple[str, ...] | list[str],
    ttl_seconds: int | None = None,
) -> tuple[str, datetime]:
    ttl = ttl_seconds or settings.dsh_access_token_ttl_seconds
    expires_at = datetime.now(UTC) + timedelta(seconds=ttl)
    payload: dict[str, Any] = {
        "sub": str(principal_id),
        "scopes": list(scopes),
        "jti": str(uuid.uuid4()),
        "iat": int(datetime.now(UTC).timestamp()),
        "exp": int(expires_at.timestamp()),
        "iss": "dsh-rh/dsh",
    }
    token = jwt.encode(payload, settings.dsh_jwt_secret, algorithm="HS256")
    return token, expires_at


def decode_access_token(raw: str) -> TokenPayload:
    try:
        payload = jwt.decode(
            raw,
            settings.dsh_jwt_secret,
            algorithms=["HS256"],
            issuer="dsh-rh/dsh",
            options={"require": ["sub", "scopes", "jti", "exp", "iss"]},
        )
    except jwt.ExpiredSignatureError:
        raise error("UNAUTHENTICATED", "访问令牌已过期", "TOKEN-EXPIRED") from None
    except jwt.PyJWTError:
        raise error("UNAUTHENTICATED", "访问令牌无效", "TOKEN-INVALID") from None
    try:
        return TokenPayload(
            principal_id=uuid.UUID(payload["sub"]),
            scopes=tuple(payload.get("scopes", [])),
            token_id=uuid.UUID(payload["jti"]),
            expires_at=datetime.fromtimestamp(payload["exp"], UTC),
        )
    except (KeyError, TypeError, ValueError):
        raise error("UNAUTHENTICATED", "访问令牌无效", "TOKEN-INVALID") from None


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)
