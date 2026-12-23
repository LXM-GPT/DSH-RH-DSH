"""对象集合：把多条记忆按主题组织成可复用单元（仅所有者可见）。"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import error
from . import common


def list_collections(session: Session, actor: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT c.collection_id, c.name, c.description, c.color, c.created_at, c.updated_at,
                   count(i.object_id) AS item_count
            FROM dsh.object_collections c
            LEFT JOIN dsh.collection_items i ON i.collection_id = c.collection_id
            WHERE c.owner_principal_id = :p
            GROUP BY c.collection_id
            ORDER BY c.updated_at DESC
            """
        ),
        {"p": str(actor)},
    ).mappings().all()
    return [dict(row) for row in rows]


def create_collection(session: Session, actor: uuid.UUID, payload: Any) -> dict[str, Any]:
    existing = session.execute(
        text(
            """
            SELECT collection_id FROM dsh.object_collections
            WHERE owner_principal_id = :p AND lower(name) = lower(:n)
            """
        ),
        {"p": str(actor), "n": payload.name},
    ).scalar_one_or_none()
    if existing:
        raise error("CONFLICT", "已存在同名集合", "COLLECTION-NAME")
    row = session.execute(
        text(
            """
            INSERT INTO dsh.object_collections(owner_principal_id, name, description, color)
            VALUES (:p, :n, :d, :c)
            RETURNING collection_id, name, description, color, created_at, updated_at
            """
        ),
        {
            "p": str(actor),
            "n": payload.name,
            "d": payload.description,
            "c": payload.color,
        },
    ).mappings().one()
    common.audit(session, "collection.created", actor, "COLLECTION", row["collection_id"],
                 {"name": payload.name})
    result = dict(row)
    result["item_count"] = 0
    return result


def delete_collection(session: Session, actor: uuid.UUID, collection_id: uuid.UUID) -> dict[str, Any]:
    owned = session.execute(
        text(
            """
            SELECT collection_id FROM dsh.object_collections
            WHERE collection_id = :c AND owner_principal_id = :p
            """
        ),
        {"c": str(collection_id), "p": str(actor)},
    ).scalar_one_or_none()
    if not owned:
        raise error("NOT_FOUND", "集合不存在或无权访问", "COLLECTION-NOT-FOUND")
    session.execute(
        text("DELETE FROM dsh.object_collections WHERE collection_id = :c"),
        {"c": str(collection_id)},
    )
    common.audit(session, "collection.deleted", actor, "COLLECTION", collection_id, None)
    return {"collection_id": str(collection_id), "deleted": True}


def _require_owned(session: Session, actor: uuid.UUID, collection_id: uuid.UUID) -> None:
    owned = session.execute(
        text(
            """
            SELECT collection_id FROM dsh.object_collections
            WHERE collection_id = :c AND owner_principal_id = :p
            """
        ),
        {"c": str(collection_id), "p": str(actor)},
    ).scalar_one_or_none()
    if not owned:
        raise error("NOT_FOUND", "集合不存在或无权访问", "COLLECTION-NOT-FOUND")


def add_item(
    session: Session, actor: uuid.UUID, collection_id: uuid.UUID, object_id: uuid.UUID
) -> dict[str, Any]:
    _require_owned(session, actor, collection_id)
    if not common.can_read(session, "OBJECT", object_id):
        raise error("NOT_FOUND", "记忆对象不存在或不可见", "OBJECT-NOT-FOUND")
    session.execute(
        text(
            """
            INSERT INTO dsh.collection_items(collection_id, object_id)
            VALUES (:c, :o)
            ON CONFLICT DO NOTHING
            """
        ),
        {"c": str(collection_id), "o": str(object_id)},
    )
    session.execute(
        text("UPDATE dsh.object_collections SET updated_at = now() WHERE collection_id = :c"),
        {"c": str(collection_id)},
    )
    common.audit(session, "collection.item.added", actor, "COLLECTION", collection_id,
                 {"object_id": str(object_id)})
    return {"collection_id": str(collection_id), "object_id": str(object_id), "added": True}


def remove_item(
    session: Session, actor: uuid.UUID, collection_id: uuid.UUID, object_id: uuid.UUID
) -> dict[str, Any]:
    _require_owned(session, actor, collection_id)
    session.execute(
        text(
            """
            DELETE FROM dsh.collection_items
            WHERE collection_id = :c AND object_id = :o
            """
        ),
        {"c": str(collection_id), "o": str(object_id)},
    )
    session.execute(
        text("UPDATE dsh.object_collections SET updated_at = now() WHERE collection_id = :c"),
        {"c": str(collection_id)},
    )
    common.audit(session, "collection.item.removed", actor, "COLLECTION", collection_id,
                 {"object_id": str(object_id)})
    return {"collection_id": str(collection_id), "object_id": str(object_id), "added": False}


def list_items(session: Session, actor: uuid.UUID, collection_id: uuid.UUID) -> list[dict[str, Any]]:
    _require_owned(session, actor, collection_id)
    rows = session.execute(
        text(
            """
            SELECT o.object_id, o.title, o.object_type, o.status, o.current_version_no,
                   o.space_id, s.name AS space_name, o.tags, o.updated_at, i.added_at
            FROM dsh.collection_items i
            JOIN dsh.memory_objects o ON o.object_id = i.object_id
            LEFT JOIN dsh.memory_spaces s ON s.space_id = o.space_id
            WHERE i.collection_id = :c AND o.status <> 'PURGED'
            ORDER BY i.added_at DESC
            """
        ),
        {"c": str(collection_id)},
    ).mappings().all()
    return [dict(row) for row in rows]
