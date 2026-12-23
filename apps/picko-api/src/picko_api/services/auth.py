"""P1 用户与账户。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import security
from ..config import settings
from ..errors import error


def register(session: Session, email: str, display_name: str, password: str) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            INSERT INTO picko.users(email, display_name, password_hash)
            VALUES (lower(:e), :n, :h)
            RETURNING user_id, email, display_name, status, created_at
            """
        ),
        {"e": email, "n": display_name, "h": security.hash_password(password)},
    ).mappings().one()
    return dict(row)


def _issue(session: Session, user_id: uuid.UUID) -> dict[str, Any]:
    access, expires_at = security.issue_access_token(user_id)
    raw_refresh = security.new_refresh_token()
    session.execute(
        text(
            """
            INSERT INTO picko.refresh_tokens(user_id, token_hash, expires_at)
            VALUES (:u, :h, :e)
            """
        ),
        {
            "u": str(user_id),
            "h": security.hash_token(raw_refresh),
            "e": datetime.now(UTC) + timedelta(seconds=settings.picko_refresh_token_ttl_seconds),
        },
    )
    return {
        "access_token": access,
        "refresh_token": raw_refresh,
        "token_type": "Bearer",
        "expires_at": expires_at,
    }


def login(session: Session, identifier: str, password: str) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT user_id, email, display_name, password_hash, status
            FROM picko.users
            WHERE lower(email) = lower(:i) OR lower(display_name) = lower(:i)
            """
        ),
        {"i": identifier},
    ).mappings().first()
    if not row or not security.verify_password(password, row["password_hash"]):
        raise error("UNAUTHENTICATED", "账号或口令不正确", "BAD-CREDENTIAL")
    if row["status"] != "ACTIVE":
        raise error("NOT_AUTHORIZED", "账号已停用", "USER-DISABLED")
    tokens = _issue(session, row["user_id"])
    return {"user": {k: row[k] for k in ("user_id", "email", "display_name")}, "tokens": tokens}


def refresh(session: Session, raw_refresh: str) -> dict[str, Any]:
    digest = security.hash_token(raw_refresh)
    row = session.execute(
        text(
            """
            SELECT t.token_id, t.user_id, t.expires_at, t.revoked_at, u.status
            FROM picko.refresh_tokens t
            JOIN picko.users u ON u.user_id = t.user_id
            WHERE t.token_hash = :h
            """
        ),
        {"h": digest},
    ).mappings().first()
    if not row or row["revoked_at"] or row["expires_at"] < datetime.now(UTC):
        raise error("UNAUTHENTICATED", "刷新令牌无效或已过期", "REFRESH-INVALID")
    if row["status"] != "ACTIVE":
        raise error("NOT_AUTHORIZED", "账号已停用", "USER-DISABLED")
    session.execute(
        text("UPDATE picko.refresh_tokens SET revoked_at = now() WHERE token_id = :t"),
        {"t": str(row["token_id"])},
    )
    return _issue(session, row["user_id"])


def whoami(session: Session, user_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(
        text("SELECT user_id, email, display_name, status, created_at FROM picko.users WHERE user_id = :u"),
        {"u": str(user_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "账号不存在", "USER-NOT-FOUND")
    return dict(row)
