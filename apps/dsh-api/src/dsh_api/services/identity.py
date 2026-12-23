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
        text("SELECT dsh.principal_name_exists(:n)"),
        {"n": display_name},
    ).scalar()
    if exists:
        raise error("CONFLICT", "显示名已被占用", "PRINCIPAL-EXISTS")
    # 不用 INSERT ... RETURNING：新 Agent 在建立归属前对创建者还不可见，
    # RETURNING 会被 principals 的 SELECT RLS 拦截；ID 由应用生成。
    new_principal_id = uuid.uuid4()
    effective_scopes = security.normalize_scopes(scopes, DEFAULT_SCOPES[principal_type])
    session.execute(
        text(
            """
            INSERT INTO dsh.principals(principal_id, principal_type, display_name, scopes)
            VALUES (:id, :t, :n, :s)
            """
        ),
        {
            "id": str(new_principal_id),
            "t": principal_type,
            "n": display_name,
            "s": effective_scopes,
        },
    )
    # 先建立归属，再写口令凭证：凭证表的 RLS 按“本人或名下主体”放行
    if owner_principal_id and principal_type in ("AGENT", "PERSONA", "SERVICE"):
        session.execute(
            text(
                """
                INSERT INTO dsh.agent_owners(agent_principal_id, owner_principal_id)
                VALUES (:a, :o)
                ON CONFLICT (agent_principal_id) DO NOTHING
                """
            ),
            {"a": str(new_principal_id), "o": str(owner_principal_id)},
        )
    session.execute(
        text(
            """
            INSERT INTO dsh.principal_credentials(principal_id, password_hash)
            VALUES (:p, :h)
            """
        ),
        {"p": str(new_principal_id), "h": security.hash_password(password)},
    )
    common.audit(
        session,
        "principal.created",
        actor or new_principal_id,
        "PRINCIPAL",
        new_principal_id,
        {"principal_type": principal_type, "display_name": display_name},
    )
    principal_id = session.execute(
        text(
            """
            SELECT principal_id, principal_type, display_name, status, created_at
            FROM dsh.principals WHERE principal_id = :id
            """
        ),
        {"id": str(new_principal_id)},
    ).mappings().one()
    result = dict(principal_id)
    result["owner_principal_id"] = str(owner_principal_id) if owner_principal_id else None
    result["scopes"] = effective_scopes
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
              AND dsh.is_principal_visible(p.principal_id)
            ORDER BY p.created_at DESC
            LIMIT :limit
            """
        ),
        {"t": principal_type, "limit": limit},
    ).mappings().all()
    return [dict(r) for r in rows]


def get_visible_principal(session: Session, target_id: uuid.UUID) -> dict[str, Any]:
    """对外的主体查询入口：跨账号不可见时表现为不存在。"""
    if not common.is_principal_visible(session, target_id):
        raise error("NOT_FOUND", "主体不存在", "PRINCIPAL-NOT-FOUND")
    return get_principal(session, target_id)


def update_principal(
    session: Session,
    target_id: uuid.UUID,
    actor: uuid.UUID,
    display_name: str | None,
    status: str | None,
    scopes: list[str] | None = None,
    actor_scopes: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    if not common.can_manage_principal(session, target_id):
        raise error("NOT_AUTHORIZED", "只能管理自己或自己名下的 Agent", "PRINCIPAL-FORBIDDEN")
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
    if not common.can_manage_principal(session, target_id):
        raise error("NOT_AUTHORIZED", "只能管理自己或自己名下的 Agent", "PRINCIPAL-FORBIDDEN")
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
