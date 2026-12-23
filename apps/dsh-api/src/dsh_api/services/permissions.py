"""D5 记忆权限：共享授权、访问决策、交付与数据出站隔离。"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import error
from . import common, objects


def create_grant(session: Session, actor: uuid.UUID, payload: Any) -> dict[str, Any]:
    if not common.can_admin(session, payload.resource_kind, payload.resource_id):
        raise error("NOT_AUTHORIZED", "只有资源管理者可以授权", "CANNOT_ACCESS")
    grantee = session.execute(
        text(
            """
            SELECT status FROM dsh.principal_directory_card(:p)
            """
        ),
        {"p": str(payload.grantee_principal_id)},
    ).scalar_one_or_none()
    if grantee is None:
        raise error("NOT_FOUND", "受让方主体不存在", "PRINCIPAL-NOT-FOUND")
    if grantee != "ACTIVE":
        raise error("CONFLICT", "受让方主体已停用", "PRINCIPAL-DISABLED")

    row = session.execute(
        text(
            """
            INSERT INTO dsh.share_grants
                (resource_kind, resource_id, grantor_principal_id, grantee_principal_id,
                 permissions, expires_at)
            VALUES (:kind, :rid, :grantor, :grantee, :perms, :expires)
            RETURNING grant_id, resource_kind, resource_id, grantor_principal_id,
                      grantee_principal_id, permissions, status, created_at, expires_at, revoked_at
            """
        ),
        {
            "kind": payload.resource_kind,
            "rid": str(payload.resource_id),
            "grantor": str(actor),
            "grantee": str(payload.grantee_principal_id),
            "perms": list(payload.permissions),
            "expires": payload.expires_at,
        },
    ).mappings().one()
    common.audit(session, "permission.grant_created", actor, "GRANT", row["grant_id"],
                 {"resource_kind": payload.resource_kind, "resource_id": str(payload.resource_id),
                  "grantee": str(payload.grantee_principal_id), "permissions": list(payload.permissions)})
    common.emit_outbox(session, "permission.grant.created", "GRANT", row["grant_id"],
                       {"grante": str(payload.grantee_principal_id)})
    return dict(row)


def revoke_grant(session: Session, actor: uuid.UUID, grant_id: uuid.UUID, reason: str | None) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT grant_id, resource_kind, resource_id, grantor_principal_id, status
            FROM dsh.share_grants WHERE grant_id = :id
            """
        ),
        {"id": str(grant_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "授权不存在", "GRANT-NOT-FOUND")
    if row["grantor_principal_id"] != actor and not common.can_admin(
        session, row["resource_kind"], row["resource_id"]
    ):
        raise error("NOT_AUTHORIZED", "只有授权方或资源管理者可以撤销", "CANNOT_ACCESS")
    if row["status"] == "REVOKED":
        return {"grant_id": str(grant_id), "status": "REVOKED"}

    session.execute(
        text(
            """
            UPDATE dsh.share_grants
            SET status = 'REVOKED', revoked_at = now(), revoked_by = :by, revoke_reason = :r
            WHERE grant_id = :id
            """
        ),
        {"by": str(actor), "r": reason, "id": str(grant_id)},
    )
    common.audit(session, "permission.grant_revoked", actor, "GRANT", grant_id,
                 {"reason": reason, "resource_kind": row["resource_kind"],
                  "resource_id": str(row["resource_id"])})
    common.emit_outbox(session, "permission.grant.revoked", "GRANT", grant_id, {"reason": reason})
    return {"grant_id": str(grant_id), "status": "REVOKED"}


def list_grants(session: Session, limit: int) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT grant_id, resource_kind, resource_id, grantor_principal_id, grantee_principal_id,
                   permissions, status, created_at, expires_at, revoked_at
            FROM dsh.share_grants
            ORDER BY created_at DESC
            LIMIT :limit
            """
        ),
        {"limit": limit},
    ).mappings().all()
    return [dict(r) for r in rows]


def _allow(reason: str, factors: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    return "ALLOW", reason, factors


def _deny(reason: str, factors: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    return "DENY", reason, factors


def decide(session: Session, actor: uuid.UUID, payload: Any) -> dict[str, Any]:
    factors = objects.access_factors(session, payload.resource_kind, payload.resource_id)
    if not factors.get("exists"):
        decision, reason = "DENY", "RESOURCE_NOT_FOUND"
    elif payload.operation in ("READ", "EGRESS"):
        decision, reason = (
            _allow("READ_ALLOWED", factors)
            if common.can_read(session, payload.resource_kind, payload.resource_id)
            else _deny("NO_READ_PERMISSION", factors)
        )[:2]
    elif payload.operation == "WRITE":
        decision, reason = (
            _allow("WRITE_ALLOWED", factors)
            if common.can_write(session, payload.resource_kind, payload.resource_id)
            else _deny("NO_WRITE_PERMISSION", factors)
        )[:2]
    else:
        decision, reason = (
            _allow("ADMIN_ALLOWED", factors)
            if common.can_admin(session, payload.resource_kind, payload.resource_id)
            else _deny("NO_ADMIN_PERMISSION", factors)
        )[:2]

    row = session.execute(
        text(
            """
            INSERT INTO dsh.access_decisions
                (principal_id, resource_kind, resource_id, operation, decision, reason, factors)
            VALUES (:p, :kind, :rid, :op, :decision, :reason, CAST(:factors AS jsonb))
            RETURNING decision_id, decision, reason, factors
            """
        ),
        {
            "p": str(actor),
            "kind": payload.resource_kind,
            "rid": str(payload.resource_id),
            "op": payload.operation,
            "decision": decision,
            "reason": reason,
            "factors": json.dumps(factors, ensure_ascii=False, default=str),
        },
    ).mappings().one()
    common.audit(session, "access.decided", actor, "DECISION", row["decision_id"],
                 {"resource_kind": payload.resource_kind, "resource_id": str(payload.resource_id),
                  "operation": payload.operation, "decision": decision, "reason": reason})
    result = dict(row)
    result["decision_id"] = str(result["decision_id"])
    return result


def deliver(session: Session, actor: uuid.UUID, decision_id: uuid.UUID, version_no: int | None) -> dict[str, Any]:
    decision = session.execute(
        text(
            """
            SELECT decision_id, resource_kind, resource_id, operation, decision, reason
            FROM dsh.access_decisions WHERE decision_id = :id
            """
        ),
        {"id": str(decision_id)},
    ).mappings().first()
    if not decision:
        raise error("NOT_FOUND", "访问决策不存在", "DECISION-NOT-FOUND")
    if decision["decision"] != "ALLOW" or decision["operation"] not in ("READ", "EGRESS"):
        raise error("NOT_AUTHORIZED", "该决策不允许交付", "DECISION-DENIED")
    if decision["resource_kind"] != "OBJECT":
        raise error("VALIDATION_FAILED", "交付仅支持记忆对象", "DELIVERY-SHAPE")

    object_id = decision["resource_id"]
    # 交付事务重新校验：授权撤销在此处线性化，阻断新的交付
    if not common.can_read(session, "OBJECT", object_id):
        raise error("NOT_AUTHORIZED", "读取权限已被撤销", "POLICY-DENIED")

    obj = objects.get_object(session, object_id)
    target_version = version_no or obj["current_version_no"]
    version = objects.get_version(session, object_id, target_version)
    digest = common.payload_digest(version["content"])
    provenance = objects.list_provenance(session, object_id)

    row = session.execute(
        text(
            """
            INSERT INTO dsh.access_deliveries(decision_id, version_no, payload_digest)
            VALUES (:d, :v, :h)
            RETURNING delivery_id, delivered_at
            """
        ),
        {"d": str(decision_id), "v": target_version, "h": digest},
    ).mappings().one()
    common.audit(session, "access.delivered", actor, "OBJECT", object_id,
                 {"decision_id": str(decision_id), "version_no": target_version, "digest": digest})
    return {
        "delivery_id": row["delivery_id"],
        "object_id": object_id,
        "version_no": target_version,
        "payload_digest": digest,
        "delivered_at": row["delivered_at"],
        "content": version["content"],
        "provenance": provenance,
    }


def create_egress_authorization(session: Session, actor: uuid.UUID, payload: Any) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            INSERT INTO dsh.egress_authorizations
                (principal_id, provider, purpose, allowed_scopes, expires_at)
            VALUES (:p, :provider, :purpose, :scopes, :expires)
            RETURNING egress_auth_id, provider, purpose, allowed_scopes, status, created_at, expires_at
            """
        ),
        {
            "p": str(actor),
            "provider": payload.provider,
            "purpose": payload.purpose,
            "scopes": list(payload.allowed_scopes),
            "expires": payload.expires_at,
        },
    ).mappings().one()
    common.audit(session, "egress.authorization_created", actor, "EGRESS", row["egress_auth_id"],
                 {"provider": payload.provider, "purpose": payload.purpose})
    return dict(row)


def decide_egress(session: Session, actor: uuid.UUID, payload: Any) -> dict[str, Any]:
    auth = session.execute(
        text(
            """
            SELECT egress_auth_id, provider, status, expires_at
            FROM dsh.egress_authorizations WHERE egress_auth_id = :id
            """
        ),
        {"id": str(payload.egress_auth_id)},
    ).mappings().first()
    if not auth:
        raise error("NOT_FOUND", "出站授权不存在", "EGRESS-AUTH-NOT-FOUND")

    obj = objects.get_object(session, payload.object_id)
    target_version = payload.version_no or obj["current_version_no"]

    if auth["status"] != "ACTIVE" or (auth["expires_at"] and auth["expires_at"] < datetime.now(UTC)):
        decision, reason = "DENY", "EGRESS_AUTHORIZATION_INACTIVE"
    elif not common.can_read(session, "OBJECT", payload.object_id):
        decision, reason = "DENY", "NO_READ_PERMISSION"
    else:
        decision, reason = "ALLOW", "EGRESS_ALLOWED"

    version = objects.get_version(session, payload.object_id, target_version)
    digest = common.payload_digest(version["content"])
    row = session.execute(
        text(
            """
            INSERT INTO dsh.egress_decisions
                (egress_auth_id, object_id, version_no, provider, input_digest, decision, reason)
            VALUES (:a, :o, :v, :provider, :d, :decision, :reason)
            RETURNING egress_decision_id, decision, reason, created_at
            """
        ),
        {
            "a": str(payload.egress_auth_id),
            "o": str(payload.object_id),
            "v": target_version,
            "provider": auth["provider"],
            "d": digest,
            "decision": decision,
            "reason": reason,
        },
    ).mappings().one()
    common.audit(session, "egress.decided", actor, "OBJECT", payload.object_id,
                 {"provider": auth["provider"], "decision": decision, "reason": reason,
                  "version_no": target_version})
    return {
        "egress_decision_id": row["egress_decision_id"],
        "decision": row["decision"],
        "reason": row["reason"],
        "provider": auth["provider"],
        "object_id": payload.object_id,
        "version_no": target_version,
        "input_digest": digest,
        "created_at": row["created_at"],
    }
