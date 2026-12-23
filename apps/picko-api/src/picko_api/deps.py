from __future__ import annotations

import hmac
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

from fastapi import Header
from sqlalchemy.orm import Session

from .config import settings
from .db import session_scope
from .errors import error
from .security import decode_access_token


@dataclass(frozen=True)
class CurrentUser:
    user_id: uuid.UUID
    scopes: tuple[str, ...]


def authenticate(authorization: str | None = Header(default=None)) -> CurrentUser:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise error("UNAUTHENTICATED", "缺少 Bearer 访问令牌", "AUTH-REQUIRED")
    payload = decode_access_token(authorization[len("Bearer ") :].strip())
    return CurrentUser(uuid.UUID(payload["sub"]), tuple(payload.get("scopes", [])))


def db() -> Iterator[Session]:
    with session_scope() as session:
        yield session


def bootstrap_guard(x_bootstrap_secret: str | None = Header(default=None)) -> None:
    if not x_bootstrap_secret or not hmac.compare_digest(
        x_bootstrap_secret, settings.picko_bootstrap_secret
    ):
        raise error("NOT_AUTHORIZED", "引导口令不正确", "AUTH-BOOTSTRAP")


def parse_uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise error("VALIDATION_FAILED", "标识不是合法 UUID", "UUID-INVALID") from None
