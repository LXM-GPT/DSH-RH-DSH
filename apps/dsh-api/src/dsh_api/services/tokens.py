"""API 访问令牌（PAT）：面向 DSH / Trae / Claude / 自定义脚本等客户端。"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import security
from ..errors import error
from . import common


def _target(session: Session, principal_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT principal_id, principal_type, status, scopes
            FROM dsh.principals WHERE principal_id = :p
            """
        ),
        {"p": str(principal_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "主体不存在", "PRINCIPAL-NOT-FOUND")
    if row["status"] != "ACTIVE":
        raise error("CONFLICT", "主体已停用，不能签发令牌", "PRINCIPAL-DISABLED")
    return dict(row)


def create_token(
    session: Session,
    actor: uuid.UUID,
    actor_scopes: tuple[str, ...],
    payload: Any,
) -> dict[str, Any]:
    target_id = payload.principal_id or actor
    if not common.can_manage_principal(session, target_id):
        raise error("NOT_AUTHORIZED", "只能为自己或自己名下的 Agent 签发令牌", "PRINCIPAL-FORBIDDEN")
    target = _target(session, target_id)

    scopes = security.normalize_scopes(payload.scopes, [])
    if not scopes:
        raise error("VALIDATION_FAILED", "令牌至少需要一个作用域", "SCOPE-REQUIRED")
    # 不能签发超出调用者/目标主体权限的令牌
    security.assert_scope_subset(scopes, actor_scopes)
    security.assert_scope_subset(scopes, target["scopes"] or ())

    if payload.ttl_seconds is not None and payload.expires_at is not None:
        raise error("VALIDATION_FAILED", "ttl_seconds 与 expires_at 只能给一个", "TOKEN-EXPIRY-CONFLICT")
    expires_at = payload.expires_at
    if payload.ttl_seconds is not None:
        expires_at = datetime.now(UTC) + timedelta(seconds=payload.ttl_seconds)
    if expires_at is not None and expires_at <= datetime.now(UTC):
        raise error("VALIDATION_FAILED", "令牌过期时间必须在未来", "TOKEN-EXPIRED-AT")

    raw = "dsh_pat_" + secrets.token_urlsafe(32)
    row = session.execute(
        text(
            """
            INSERT INTO dsh.api_tokens
                (principal_id, client_label, token_hash, scopes, expires_at, created_by)
            VALUES (:p, :label, :hash, :scopes, :expires, :by)
            RETURNING token_id, principal_id, client_label, scopes, expires_at, created_at
            """
        ),
        {
            "p": str(target_id),
            "label": payload.client_label,
            "hash": security.hash_token(raw),
            "scopes": scopes,
            "expires": expires_at,
            "by": str(actor),
        },
    ).mappings().one()
    common.audit(
        session,
        "api_token.created",
        actor,
        "TOKEN",
        row["token_id"],
        {
            "client_label": payload.client_label,
            "principal_id": str(target_id),
            "scopes": scopes,
            "expires_at": expires_at.isoformat() if expires_at else None,
        },
    )
    result = dict(row)
    result["token_id"] = str(result["token_id"])
    result["principal_id"] = str(result["principal_id"])
    result["token"] = raw
    return result


def list_tokens(session: Session, actor: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT token_id, principal_id, client_label, scopes, expires_at,
                   revoked_at, last_used_at, created_at
            FROM dsh.api_tokens
            WHERE dsh.can_manage_principal(principal_id)
            ORDER BY created_at DESC
            """
        ),
        {},
    ).mappings().all()
    items = []
    for row in rows:
        item = dict(row)
        item["token_id"] = str(item["token_id"])
        item["principal_id"] = str(item["principal_id"])
        items.append(item)
    return items


def revoke_token(
    session: Session,
    actor: uuid.UUID,
    actor_scopes: tuple[str, ...],
    token_id: uuid.UUID,
) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT token_id, principal_id, revoked_at
            FROM dsh.api_tokens WHERE token_id = :t
            """
        ),
        {"t": str(token_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "令牌不存在", "TOKEN-NOT-FOUND")
    if not common.can_manage_principal(session, row["principal_id"]):
        raise error("NOT_AUTHORIZED", "只能撤销自己或自己名下 Agent 的令牌", "PRINCIPAL-FORBIDDEN")
    if row["revoked_at"] is None:
        session.execute(
            text("UPDATE dsh.api_tokens SET revoked_at = now() WHERE token_id = :t"),
            {"t": str(token_id)},
        )
        common.audit(session, "api_token.revoked", actor, "TOKEN", token_id, {})
    return {"token_id": str(token_id), "revoked": True}
