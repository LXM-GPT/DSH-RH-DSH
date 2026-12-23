"""D1 身份与主体、D15 认证入口。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import security
from ..config import settings
from ..errors import error
from . import common

DEFAULT_SCOPES = {
    "HUMAN": list(security.ALL_SCOPES),
    "AGENT": [security.SCOPE_MEMORY_READ, security.SCOPE_MEMORY_WRITE, security.SCOPE_AGENT_INVOKE],
    "PERSONA": [security.SCOPE_MEMORY_READ, security.SCOPE_MEMORY_WRITE],
    "SERVICE": [security.SCOPE_MEMORY_READ, security.SCOPE_MEMORY_WRITE, security.SCOPE_AUDIT_READ],
}


def create_principal(
    session: Session,
    principal_type: str,
    display_name: str,
    password: str,
    scopes: list[str] | None = None,
    actor: uuid.UUID | None = None,
    owner_principal_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    exists = session.execute(
        text("SELECT 1 FROM dsh.principals WHERE lower(display_name) = lower(:n)"),
        {"n": display_name},
    ).scalar()
    if exists:
        raise error("CONFLICT", "显示名已被占用", "PRINCIPAL-EXISTS")
    principal_id = session.execute(
        text(
            """
            INSERT INTO dsh.principals(principal_type, display_name, scopes)
            VALUES (:t, :n, :s)
            RETURNING principal_id, principal_type, display_name, status, created_at
            """
        ),
        {
            "t": principal_type,
            "n": display_name,
            "s": security.normalize_scopes(scopes, DEFAULT_SCOPES[principal_type]),
        },
    ).mappings().one()
    session.execute(
        text(
            """
            INSERT INTO dsh.principal_credentials(principal_id, password_hash)
            VALUES (:p, :h)
            """
        ),
        {"p": str(principal_id["principal_id"]), "h": security.hash_password(password)},
    )
    common.audit(
        session,
        "principal.created",
        actor or principal_id["principal_id"],
        "PRINCIPAL",
        principal_id["principal_id"],
        {"principal_type": principal_type, "display_name": display_name},
    )
    # Agent/Persona 首次接入即绑定人类归属：之后它可自主建空间，但归属不变
    if owner_principal_id and principal_type in ("AGENT", "PERSONA"):
        session.execute(
            text(
                """
                INSERT INTO dsh.agent_owners(agent_principal_id, owner_principal_id)
                VALUES (:a, :o)
                ON CONFLICT (agent_principal_id) DO NOTHING
                """
            ),
            {"a": str(principal_id["principal_id"]), "o": str(owner_principal_id)},
        )
    result = dict(principal_id)
    result["owner_principal_id"] = str(owner_principal_id) if owner_principal_id else None
    result["scopes"] = security.normalize_scopes(scopes, DEFAULT_SCOPES[principal_type])
    return result


def get_principal(session: Session, principal_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT p.principal_id, p.principal_type, p.display_name, p.status, p.created_at, p.scopes,
                   (SELECT count(*) FROM dsh.principal_credentials c WHERE c.principal_id = p.principal_id)
                     AS has_credential
            FROM dsh.principals p
            WHERE p.principal_id = :id
            """
        ),
        {"id": str(principal_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "主体不存在", "PRINCIPAL-NOT-FOUND")
    return dict(row)


def list_principals(
    session: Session, requester_id: uuid.UUID, principal_type: str | None, limit: int
) -> list[dict[str, Any]]:
    """按主体粒度隔离可见性：人类可见人类与自己的 Agent；Agent 只见自己与归属人类。"""
    rows = session.execute(
        text(
            """
            SELECT p.principal_id, p.principal_type, p.display_name, p.status, p.created_at,
                   o.owner_principal_id
            FROM dsh.principals p
            LEFT JOIN dsh.agent_owners o ON o.agent_principal_id = p.principal_id
            WHERE (CAST(:t AS text) IS NULL OR p.principal_type = CAST(:t AS text))
              AND (
                    p.principal_id = :me
                 OR (
                      p.principal_type = 'HUMAN'
                      AND EXISTS (
                          SELECT 1 FROM dsh.principals self
                          WHERE self.principal_id = :me AND self.principal_type = 'HUMAN'
                      )
                    )
                 OR o.owner_principal_id = :me
                 OR EXISTS (
                      SELECT 1 FROM dsh.agent_owners mine
                      WHERE mine.agent_principal_id = :me
                        AND mine.owner_principal_id = p.principal_id
                 )
              )
            ORDER BY p.created_at DESC
            LIMIT :limit
            """
        ),
        {"t": principal_type, "limit": limit, "me": str(requester_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def update_principal(
    session: Session,
    target_id: uuid.UUID,
    actor: uuid.UUID,
    display_name: str | None,
    status: str | None,
    scopes: list[str] | None = None,
    actor_scopes: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    current = get_principal(session, target_id)
    if status == "DISABLED" and target_id == actor:
        raise error("CONFLICT", "不能停用自身", "SELF-DISABLE")
    normalized = None
    if scopes is not None:
        normalized = security.normalize_scopes(scopes, [])
        if not normalized:
            raise error("VALIDATION_FAILED", "主体至少需要一个作用域", "SCOPE-REQUIRED")
        security.assert_scope_subset(normalized, actor_scopes or ())
    session.execute(
        text(
            """
            UPDATE dsh.principals
            SET display_name = coalesce(:n, display_name),
                status = coalesce(:s, status),
                scopes = coalesce(CAST(:scopes AS text[]), scopes),
                disabled_at = CASE WHEN :s = 'DISABLED' THEN now() ELSE disabled_at END
            WHERE principal_id = :id
            """
        ),
        {"n": display_name, "s": status, "scopes": normalized, "id": str(target_id)},
    )
    common.audit(
        session, "principal.updated", actor, "PRINCIPAL", target_id,
        {"from_status": current["status"], "to_status": status, "display_name": display_name,
         "scopes": normalized},
    )
    return get_principal(session, target_id)


def set_credential(session: Session, target_id: uuid.UUID, actor: uuid.UUID, password: str) -> None:
    get_principal(session, target_id)
    session.execute(
        text(
            """
            INSERT INTO dsh.principal_credentials(principal_id, password_hash, updated_at)
            VALUES (:p, :h, now())
            ON CONFLICT (principal_id)
            DO UPDATE SET password_hash = EXCLUDED.password_hash, updated_at = now()
            """
        ),
        {"p": str(target_id), "h": security.hash_password(password)},
    )
    common.audit(session, "principal.credential_rotated", actor, "PRINCIPAL", target_id, {})


def _resolve_identifier(session: Session, identifier: str) -> dict[str, Any]:
    try:
        principal_uuid = uuid.UUID(identifier)
        row = get_principal(session, principal_uuid)
    except ValueError:
        found = session.execute(
            text(
                """
                SELECT principal_id, principal_type, display_name, status, created_at, scopes
                FROM dsh.principals WHERE lower(display_name) = lower(:n)
                """
            ),
            {"n": identifier},
        ).mappings().first()
        if not found:
            raise error("NOT_FOUND", "主体不存在", "PRINCIPAL-NOT-FOUND") from None
        row = dict(found)
    if row["status"] != "ACTIVE":
        raise error("NOT_AUTHORIZED", "主体已被停用", "PRINCIPAL-DISABLED")
    return row


def login(session: Session, identifier: str, password: str, ttl_seconds: int | None = None) -> dict[str, Any]:
    principal = _resolve_identifier(session, identifier)
    credential = session.execute(
        text("SELECT password_hash FROM dsh.principal_credentials WHERE principal_id = :p"),
        {"p": str(principal["principal_id"])},
    ).scalar_one_or_none()
    if not credential or not security.verify_password(password, credential):
        common.audit(session, "auth.login_failed", principal["principal_id"], "PRINCIPAL",
                     principal["principal_id"], {"reason": "BAD_CREDENTIAL"})
        raise error("UNAUTHENTICATED", "主体标识或口令不正确", "BAD-CREDENTIAL")

    scopes = list(principal.get("scopes") or DEFAULT_SCOPES[principal["principal_type"]])
    access, expires_at = security.issue_access_token(principal["principal_id"], scopes, ttl_seconds)
    refresh_raw = security.new_refresh_token()
    refresh_expires = datetime.now(UTC) + timedelta(seconds=settings.dsh_refresh_token_ttl_seconds)
    session.execute(
        text(
            """
            INSERT INTO dsh.refresh_tokens(principal_id, token_hash, scopes, expires_at)
            VALUES (:p, :h, :s, :e)
            """
        ),
        {
            "p": str(principal["principal_id"]),
            "h": security.hash_token(refresh_raw),
            "s": scopes,
            "e": refresh_expires,
        },
    )
    common.audit(session, "auth.login", principal["principal_id"], "PRINCIPAL",
                 principal["principal_id"], {"scopes": scopes})
    return {
        "access_token": access,
        "refresh_token": refresh_raw,
        "token_type": "Bearer",
        "expires_at": expires_at,
        "scopes": scopes,
    }


def refresh(session: Session, raw_refresh: str, ttl_seconds: int | None = None) -> dict[str, Any]:
    digest = security.hash_token(raw_refresh)
    row = session.execute(
        text(
            """
            SELECT t.token_id, t.principal_id, t.scopes, t.expires_at, t.revoked_at,
                   p.principal_type, p.display_name, p.status
            FROM dsh.refresh_tokens t
            JOIN dsh.principals p ON p.principal_id = t.principal_id
            WHERE t.token_hash = :h
            """
        ),
        {"h": digest},
    ).mappings().first()
    if not row or row["revoked_at"] is not None or row["expires_at"] < datetime.now(UTC):
        raise error("UNAUTHENTICATED", "刷新令牌无效或已过期", "REFRESH-INVALID")
    if row["status"] != "ACTIVE":
        raise error("NOT_AUTHORIZED", "主体已被停用", "PRINCIPAL-DISABLED")

    session.execute(
        text("UPDATE dsh.refresh_tokens SET revoked_at = now() WHERE token_id = :t"),
        {"t": str(row["token_id"])},
    )
    scopes = tuple(row["scopes"])
    access, expires_at = security.issue_access_token(row["principal_id"], scopes, ttl_seconds)
    new_raw = security.new_refresh_token()
    refresh_expires = datetime.now(UTC) + timedelta(seconds=settings.dsh_refresh_token_ttl_seconds)
    session.execute(
        text(
            """
            INSERT INTO dsh.refresh_tokens(principal_id, token_hash, scopes, expires_at)
            VALUES (:p, :h, :s, :e)
            """
        ),
        {"p": str(row["principal_id"]), "h": security.hash_token(new_raw), "s": list(scopes), "e": refresh_expires},
    )
    common.audit(session, "auth.refresh", row["principal_id"], "PRINCIPAL", row["principal_id"], {})
    return {
        "access_token": access,
        "refresh_token": new_raw,
        "token_type": "Bearer",
        "expires_at": expires_at,
        "scopes": list(scopes),
    }


def revoke_sessions(session: Session, principal_id: uuid.UUID) -> int:
    """撤销该主体全部刷新令牌；已签发的短期访问令牌在过期前仍有效。"""
    count = session.execute(
        text(
            """
            UPDATE dsh.refresh_tokens SET revoked_at = now()
            WHERE principal_id = :p AND revoked_at IS NULL
            """
        ),
        {"p": str(principal_id)},
    ).rowcount
    common.audit(session, "auth.revoke_all", principal_id, "PRINCIPAL", principal_id, {"revoked": count})
    return int(count or 0)


def whoami(session: Session, principal_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT principal_id, principal_type, display_name, status
            FROM dsh.principals WHERE principal_id = :id
            """
        ),
        {"id": str(principal_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "主体不存在", "PRINCIPAL-NOT-FOUND")
    return dict(row)
