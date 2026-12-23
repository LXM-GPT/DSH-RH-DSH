"""D10 生命周期与 D11 转移/恢复。"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import error
from . import common, objects


def _expire_rows(session: Session, actor_for_row) -> dict[str, Any]:
    rows = session.execute(
        text(
            """
            UPDATE dsh.memory_objects
            SET status = 'ARCHIVED', updated_at = now()
            WHERE status = 'ACTIVE'
              AND expires_at IS NOT NULL AND expires_at <= now()
            RETURNING object_id, title, owner_principal_id
            """
        )
    ).mappings().all()
    for row in rows:
        common.audit(session, "memory_object.expired", actor_for_row(row), "OBJECT", row["object_id"],
                     {"title": row["title"], "reason": "LIFECYCLE_EXPIRED"})
        session.execute(
            text(
                """
                INSERT INTO dsh.memory_object_states(object_id, version_no, state_kind, source_ref)
                SELECT object_id, current_version_no, 'DERIVED', 'lifecycle:expired'
                FROM dsh.memory_objects WHERE object_id = :o
                """
            ),
            {"o": str(row["object_id"])},
        )
    return {
        "expired": len(rows),
        "objects": [
            {"object_id": row["object_id"], "title": row["title"]} for row in rows
        ],
    }


def expire_due(session: Session, actor: uuid.UUID) -> dict[str, Any]:
    """把已过有效期但仍为 ACTIVE 的对象归档（D10.5 / D10.6 / D10.10）。"""
    return _expire_rows(session, lambda row: actor)


def expire_due_global(session: Session) -> dict[str, Any]:
    """后台巡检入口：跨主体归档到期对象，审计记在对象所有者名下。"""
    return _expire_rows(session, lambda row: row["owner_principal_id"])


def restore_object(session: Session, actor: uuid.UUID, object_id: uuid.UUID) -> dict[str, Any]:
    """归档对象恢复为 ACTIVE（D10.7 / D11.18 / D11.20）。"""
    obj = objects.get_object(session, object_id)
    if obj["status"] == "ACTIVE":
        return obj
    if obj["status"] != "ARCHIVED":
        raise error("CONFLICT", "只有已归档对象可以恢复", "RESTORE-NOT-ARCHIVED")
    if not common.can_write(session, "OBJECT", object_id):
        raise error("NOT_AUTHORIZED", "没有恢复该对象的权限", "CANNOT_ACCESS")
    session.execute(
        text("UPDATE dsh.memory_objects SET status = 'ACTIVE', updated_at = now() WHERE object_id = :o"),
        {"o": str(object_id)},
    )
    common.audit(session, "memory_object.restored", actor, "OBJECT", object_id, {"from_status": "ARCHIVED"})
    return objects.get_object(session, object_id)


def transfer_ownership(
    session: Session,
    actor: uuid.UUID,
    object_id: uuid.UUID,
    new_owner_principal_id: uuid.UUID,
    reason: str | None,
) -> dict[str, Any]:
    """记忆所有权转移（D11.14 / D11.15 / D11.17）。"""
    obj = objects.get_object(session, object_id)
    if not common.can_admin(session, "OBJECT", object_id):
        raise error("NOT_AUTHORIZED", "只有对象所有者可以转移所有权", "CANNOT_ACCESS")
    if new_owner_principal_id == obj["owner_principal_id"]:
        raise error("VALIDATION_FAILED", "目标主体已经是所有者", "TRANSFER-SAME-OWNER")
    target = session.execute(
        text(
            """
            SELECT principal_id, display_name, status
            FROM dsh.principal_directory_card(:p)
            """
        ),
        {"p": str(new_owner_principal_id)},
    ).mappings().first()
    if not target or target["status"] != "ACTIVE":
        raise error("NOT_FOUND", "目标主体不存在或已停用", "TRANSFER-TARGET-NOT-FOUND")

    session.execute(
        text("SELECT dsh.transfer_object_owner(:o, :n)"),
        {"n": str(new_owner_principal_id), "o": str(object_id)},
    )
    common.audit(
        session,
        "memory_object.ownership_transferred",
        actor,
        "OBJECT",
        object_id,
        {
            "from_principal_id": str(obj["owner_principal_id"]),
            "to_principal_id": str(new_owner_principal_id),
            "reason": reason,
        },
    )
    # 转移完成后调用者已不再是所有者，按 RLS 无法再读该对象，直接返回转移结果
    return {
        "object_id": str(object_id),
        "owner_principal_id": str(new_owner_principal_id),
        "previous_owner_principal_id": str(obj["owner_principal_id"]),
        "transferred": True,
    }


def stats(session: Session) -> dict[str, Any]:
    rows = session.execute(
        text("SELECT status, count(*) AS total FROM dsh.memory_objects GROUP BY status")
    ).mappings().all()
    counts = {row["status"]: row["total"] for row in rows}
    expiring = session.execute(
        text(
            """
            SELECT count(*) FROM dsh.memory_objects
            WHERE status = 'ACTIVE' AND expires_at IS NOT NULL
              AND expires_at <= now() + interval '7 days'
            """
        )
    ).scalar_one()
    return {
        "counts": counts,
        "active": counts.get("ACTIVE", 0),
        "archived": counts.get("ARCHIVED", 0),
        "expiring_in_7_days": expiring,
    }
