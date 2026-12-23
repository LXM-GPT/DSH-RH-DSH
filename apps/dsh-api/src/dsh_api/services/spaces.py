"""D2 Memory Space。"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import error
from . import common


def create_space(
    session: Session,
    owner: uuid.UUID,
    space_type: str,
    name: str,
    description: str | None,
    parent_space_id: uuid.UUID | None,
) -> dict[str, Any]:
    if parent_space_id is not None and not common.can_read(session, "SPACE", parent_space_id):
        raise error("NOT_FOUND", "父空间不存在或不可见", "SPACE-NOT-FOUND")
    row = session.execute(
        text(
            """
            INSERT INTO dsh.memory_spaces(space_type, name, description, owner_principal_id, parent_space_id)
            VALUES (:t, :n, :d, :o, :p)
            RETURNING space_id, space_type, name, description, owner_principal_id,
                      parent_space_id, status, created_at
            """
        ),
        {
            "t": space_type,
            "n": name,
            "d": description,
            "o": str(owner),
            "p": str(parent_space_id) if parent_space_id else None,
        },
    ).mappings().one()
    space_id = row["space_id"]
    if space_type in ("PROJECT", "SHARED", "ORGANIZATION"):
        session.execute(
            text(
                """
                INSERT INTO dsh.space_memberships(space_id, principal_id, role)
                VALUES (:s, :p, 'OWNER')
                ON CONFLICT DO NOTHING
                """
            ),
            {"s": str(space_id), "p": str(owner)},
        )
    common.audit(session, "space.created", owner, "SPACE", space_id,
                 {"space_type": space_type, "name": name})
    common.emit_outbox(session, "space.created", "SPACE", space_id, {"name": name})
    result = dict(row)
    result["object_count"] = 0
    return result


def list_spaces(session: Session, include_archived: bool) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT s.space_id, s.space_type, s.name, s.description, s.owner_principal_id,
                   s.parent_space_id, s.status, s.created_at,
                   (SELECT count(*) FROM dsh.memory_objects o
                    WHERE o.space_id = s.space_id AND o.status <> 'PURGED') AS object_count
            FROM dsh.memory_spaces s
            WHERE s.status <> 'DELETED'
              AND (:include_archived OR s.status = 'ACTIVE')
            ORDER BY s.created_at DESC
            """
        ),
        {"include_archived": include_archived},
    ).mappings().all()
    return [dict(r) for r in rows]


def space_tree(session: Session, include_archived: bool) -> dict[str, Any]:
    """按 parent_space_id 组装空间层级：嵌套树 + 带 depth/path 的扁平列表。"""
    items = list_spaces(session, include_archived)
    nodes: dict[str, dict[str, Any]] = {
        str(item["space_id"]): {**item, "children": []} for item in items
    }
    roots: list[dict[str, Any]] = []
    for node in nodes.values():
        parent = str(node["parent_space_id"]) if node["parent_space_id"] else None
        if parent and parent in nodes:
            nodes[parent]["children"].append(node)
        else:
            roots.append(node)

    def sort_children(children: list[dict[str, Any]]) -> None:
        children.sort(key=lambda item: (item["name"] or ""))
        for child in children:
            sort_children(child["children"])

    sort_children(roots)

    flat: list[dict[str, Any]] = []

    def walk(children: list[dict[str, Any]], depth: int, path: list[str]) -> None:
        for child in children:
            child["depth"] = depth
            child["path"] = path + [child["name"]]
            flat.append(
                {
                    "space_id": str(child["space_id"]),
                    "name": child["name"],
                    "space_type": child["space_type"],
                    "status": child["status"],
                    "parent_space_id": str(child["parent_space_id"])
                    if child["parent_space_id"]
                    else None,
                    "object_count": child["object_count"],
                    "depth": child["depth"],
                    "path": child["path"],
                }
            )
            walk(child["children"], depth + 1, child["path"])

    walk(roots, 0, [])
    return {"tree": roots, "flat": flat, "roots": len(roots), "total": len(flat)}


def get_space(session: Session, space_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT s.space_id, s.space_type, s.name, s.description, s.owner_principal_id,
                   s.parent_space_id, s.status, s.created_at,
                   (SELECT count(*) FROM dsh.memory_objects o
                    WHERE o.space_id = s.space_id AND o.status <> 'PURGED') AS object_count
            FROM dsh.memory_spaces s WHERE s.space_id = :id
            """
        ),
        {"id": str(space_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "空间不存在或不可见", "SPACE-NOT-FOUND")
    return dict(row)


def update_space(
    session: Session,
    actor: uuid.UUID,
    space_id: uuid.UUID,
    name: str | None,
    description: str | None,
) -> dict[str, Any]:
    if not common.can_admin(session, "SPACE", space_id):
        raise error("NOT_AUTHORIZED", "需要空间管理权限", "SPACE-FORBIDDEN")
    session.execute(
        text(
            """
            UPDATE dsh.memory_spaces
            SET name = coalesce(:n, name),
                description = coalesce(:d, description)
            WHERE space_id = :id
            """
        ),
        {"n": name, "d": description, "id": str(space_id)},
    )
    common.audit(session, "space.updated", actor, "SPACE", space_id, {"name": name})
    return get_space(session, space_id)


def archive_space(session: Session, actor: uuid.UUID, space_id: uuid.UUID, reason: str | None) -> dict[str, Any]:
    space = get_space(session, space_id)
    if not common.can_admin(session, "SPACE", space_id):
        raise error("NOT_AUTHORIZED", "需要空间管理权限", "SPACE-FORBIDDEN")
    if space["status"] == "ARCHIVED":
        return space
    session.execute(
        text(
            """
            UPDATE dsh.memory_spaces SET status = 'ARCHIVED', archived_at = now()
            WHERE space_id = :id
            """
        ),
        {"id": str(space_id)},
    )
    common.audit(session, "space.archived", actor, "SPACE", space_id, {"reason": reason})
    common.emit_outbox(session, "space.archived", "SPACE", space_id, {"reason": reason})
    return get_space(session, space_id)


def migrate_space(
    session: Session, actor: uuid.UUID, space_id: uuid.UUID, target_space_id: uuid.UUID
) -> dict[str, Any]:
    """把源空间的活动对象整体迁移到目标空间（对象 ID 与版本不变）。"""
    if space_id == target_space_id:
        raise error("VALIDATION_FAILED", "源空间与目标空间不能相同", "SPACE-SAME-TARGET")
    if not common.can_admin(session, "SPACE", space_id):
        raise error("NOT_AUTHORIZED", "需要源空间管理权限", "SPACE-FORBIDDEN")
    if not common.can_admin(session, "SPACE", target_space_id):
        raise error("NOT_AUTHORIZED", "需要目标空间管理权限", "SPACE-FORBIDDEN")
    source = get_space(session, space_id)
    target = get_space(session, target_space_id)
    for space in (source, target):
        if space["status"] != "ACTIVE":
            raise error("VALIDATION_FAILED", "只有 ACTIVE 空间可以迁移", "SPACE-NOT-ACTIVE")

    moved = session.execute(
        text(
            """
            UPDATE dsh.memory_objects
            SET space_id = :target, updated_at = now()
            WHERE space_id = :source AND status = 'ACTIVE'
            """
        ),
        {"target": str(target_space_id), "source": str(space_id)},
    ).rowcount
    session.execute(
        text(
            """
            UPDATE dsh.retrieval_documents
            SET space_id = :target
            WHERE space_id = :source
            """
        ),
        {"target": str(target_space_id), "source": str(space_id)},
    )
    common.audit(session, "space.migrated", actor, "SPACE", space_id,
                 {"target_space_id": str(target_space_id), "objects": moved})
    common.emit_outbox(session, "space.migrated", "SPACE", space_id,
                       {"target_space_id": str(target_space_id), "objects": moved})
    return {
        "space_id": str(space_id),
        "target_space_id": str(target_space_id),
        "moved_objects": moved,
    }


def delete_space(session: Session, actor: uuid.UUID, space_id: uuid.UUID) -> dict[str, Any]:
    """删除空间：必须已清空活动对象，删除后不可再写入。"""
    if not common.can_admin(session, "SPACE", space_id):
        raise error("NOT_AUTHORIZED", "需要空间管理权限", "SPACE-FORBIDDEN")
    active = session.execute(
        text(
            """
            SELECT count(*) FROM dsh.memory_objects
            WHERE space_id = :id AND status = 'ACTIVE'
            """
        ),
        {"id": str(space_id)},
    ).scalar_one()
    if active:
        raise error("CONFLICT", f"空间仍有 {active} 条活动记忆，请先迁移或归档", "SPACE-NOT-EMPTY")
    children = session.execute(
        text("SELECT count(*) FROM dsh.memory_spaces WHERE parent_space_id = :id AND status <> 'DELETED'"),
        {"id": str(space_id)},
    ).scalar_one()
    if children:
        raise error("CONFLICT", "存在未删除的子空间，请先处理", "SPACE-HAS-CHILDREN")
    session.execute(
        text(
            """
            UPDATE dsh.memory_spaces
            SET status = 'DELETED', archived_at = coalesce(archived_at, now())
            WHERE space_id = :id
            """
        ),
        {"id": str(space_id)},
    )
    common.audit(session, "space.deleted", actor, "SPACE", space_id, None)
    common.emit_outbox(session, "space.deleted", "SPACE", space_id, None)
    return {"space_id": str(space_id), "deleted": True}


def add_member(
    session: Session,
    actor: uuid.UUID,
    space_id: uuid.UUID,
    principal_id: uuid.UUID,
    role: str,
) -> dict[str, Any]:
    if not common.can_admin(session, "SPACE", space_id):
        raise error("NOT_AUTHORIZED", "需要空间管理权限", "SPACE-FORBIDDEN")
    exists = session.execute(
        text("SELECT 1 FROM dsh.principals WHERE principal_id = :p"), {"p": str(principal_id)}
    ).scalar()
    if not exists:
        raise error("NOT_FOUND", "主体不存在", "PRINCIPAL-NOT-FOUND")
    session.execute(
        text(
            """
            INSERT INTO dsh.space_memberships(space_id, principal_id, role)
            VALUES (:s, :p, :r)
            ON CONFLICT (space_id, principal_id) DO UPDATE SET role = EXCLUDED.role
            """
        ),
        {"s": str(space_id), "p": str(principal_id), "r": role},
    )
    common.audit(session, "space.member_added", actor, "SPACE", space_id,
                 {"principal_id": str(principal_id), "role": role})
    return {"space_id": str(space_id), "principal_id": str(principal_id), "role": role}


def list_members(session: Session, space_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT m.space_id, m.principal_id, p.display_name, m.role, m.joined_at
            FROM dsh.space_memberships m
            JOIN dsh.principals p ON p.principal_id = m.principal_id
            WHERE m.space_id = :s
            ORDER BY m.joined_at
            """
        ),
        {"s": str(space_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def remove_member(session: Session, actor: uuid.UUID, space_id: uuid.UUID, principal_id: uuid.UUID) -> None:
    if not common.can_admin(session, "SPACE", space_id):
        raise error("NOT_AUTHORIZED", "需要空间管理权限", "SPACE-FORBIDDEN")
    session.execute(
        text("DELETE FROM dsh.space_memberships WHERE space_id = :s AND principal_id = :p"),
        {"s": str(space_id), "p": str(principal_id)},
    )
    common.audit(session, "space.member_removed", actor, "SPACE", space_id,
                 {"principal_id": str(principal_id)})
