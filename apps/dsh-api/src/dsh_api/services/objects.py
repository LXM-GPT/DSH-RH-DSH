"""D3 Memory Object / D7 关系 / D8 溯源 / D9 版本 / D10 生命周期。"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import settings
from ..errors import AppError, error
from . import common

logger = logging.getLogger(__name__)


def _auto_project(session: Session, actor: uuid.UUID, object_id: uuid.UUID, version_no: int) -> None:
    """写入后自动生成检索投影；投影/Embedding 失败不阻断记忆保存。"""
    if not settings.dsh_auto_project_on_write:
        return
    from . import retrieval

    try:
        with session.begin_nested():
            retrieval.project_object(
                session,
                actor,
                object_id,
                version_no,
                allow_embedding_failure=True,
                embedding_timeout=settings.dsh_embedding_auto_timeout_seconds,
            )
    except AppError as exc:
        logger.warning(
            "自动投影跳过 object=%s reason=%s", object_id, exc.constraint or exc.error_code
        )
    except Exception:  # noqa: BLE001 - 投影失败不影响权威记忆写入
        logger.exception("自动投影失败 object=%s", object_id)

OBJECT_WITH_VERSION_SQL = """
SELECT o.object_id, o.space_id, o.object_type, o.title, o.owner_principal_id, o.status,
       o.current_version_no, o.created_at, o.updated_at, o.tags, o.expires_at,
       s.name AS space_name,
       v.content, v.content_text, v.content_hash,
       EXISTS (
           SELECT 1 FROM dsh.object_pins p
           WHERE p.object_id = o.object_id AND p.principal_id = dsh.current_principal()
       ) AS pinned
FROM dsh.memory_objects o
LEFT JOIN dsh.memory_spaces s ON s.space_id = o.space_id
LEFT JOIN dsh.memory_object_versions v
       ON v.object_id = o.object_id AND v.version_no = o.current_version_no
WHERE o.object_id = :id
"""


def _insert_version(
    session: Session,
    actor: uuid.UUID,
    object_id: uuid.UUID,
    version_no: int,
    content: Any,
    content_text: str,
    change_summary: str | None,
) -> dict[str, Any]:
    normalized, text_content = common.normalize_content(content)
    digest = common.content_hash(normalized)
    row = session.execute(
        text(
            """
            INSERT INTO dsh.memory_object_versions
                (object_id, version_no, content, content_text, content_hash, change_summary, created_by)
            VALUES (:o, :v, CAST(:c AS jsonb), :t, :h, :s, :b)
            RETURNING version_id, object_id, version_no, content, content_text, content_hash,
                      change_summary, created_by, created_at
            """
        ),
        {
            "o": str(object_id),
            "v": version_no,
            "c": json.dumps(normalized, ensure_ascii=False, default=str),
            "t": text_content,
            "h": digest,
            "s": change_summary,
            "b": str(actor),
        },
    ).mappings().one()
    return dict(row)


def _insert_provenance(
    session: Session,
    actor: uuid.UUID,
    object_id: uuid.UUID,
    version_no: int,
    source_type: str,
    source_ref: str | None,
    source_excerpt: str | None,
    confidence: float | None,
) -> None:
    session.execute(
        text(
            """
            INSERT INTO dsh.provenance_records
                (object_id, version_no, source_type, source_ref, source_excerpt, confidence, recorded_by)
            VALUES (:o, :v, :t, :r, :e, :c, :b)
            """
        ),
        {
            "o": str(object_id), "v": version_no, "t": source_type, "r": source_ref,
            "e": source_excerpt, "c": confidence, "b": str(actor),
        },
    )


def create_object(
    session: Session,
    actor: uuid.UUID,
    actor_type: str,
    payload: Any,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    fingerprint = common.payload_digest(payload.model_dump(mode="json"))
    cached = common.begin_idempotent(session, actor, idempotency_key, fingerprint)
    if cached is not None:
        return cached

    if not common.can_write(session, "SPACE", payload.space_id):
        raise error("NOT_AUTHORIZED", "当前主体不能写入该空间", "SPACE-FORBIDDEN")

    normalized, content_text = common.normalize_content(payload.content)
    object_id = session.execute(
        text(
            """
            INSERT INTO dsh.memory_objects
                (space_id, object_type, title, owner_principal_id, current_version_no, tags, expires_at)
            VALUES (:s, :t, :title, :o, 1, :tags, :expires_at)
            RETURNING object_id
            """
        ),
        {
            "s": str(payload.space_id),
            "t": payload.object_type,
            "title": payload.title,
            "o": str(actor),
            "tags": list(payload.tags),
            "expires_at": payload.expires_at,
        },
    ).scalar_one()

    _insert_version(session, actor, object_id, 1, payload.content, content_text, payload.change_summary)
    session.execute(
        text(
            """
            INSERT INTO dsh.memory_object_states(object_id, version_no, state_kind, source_ref)
            VALUES (:o, 1, 'SOURCE', :r)
            """
        ),
        {"o": str(object_id), "r": f"principal:{actor}"},
    )
    source_type = "AGENT_OUTPUT" if actor_type in ("AGENT", "PERSONA") else "USER_INPUT"
    _insert_provenance(session, actor, object_id, 1, source_type, f"principal:{actor}", None, payload.confidence)
    _auto_project(session, actor, object_id, 1)

    common.audit(session, "memory_object.created", actor, "OBJECT", object_id,
                 {"space_id": str(payload.space_id), "object_type": payload.object_type,
                  "content_hash": common.content_hash(normalized), "tags": payload.tags})
    common.emit_outbox(session, "memory.object.created", "OBJECT", object_id,
                       {"space_id": str(payload.space_id), "version_no": 1})
    result = get_object(session, object_id)
    common.finish_idempotent(session, actor, idempotency_key, result)
    return result


def get_object(session: Session, object_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(text(OBJECT_WITH_VERSION_SQL), {"id": str(object_id)}).mappings().first()
    if not row:
        raise error("NOT_FOUND", "记忆对象不存在或不可见", "OBJECT-NOT-FOUND")
    return dict(row)


def list_objects(
    session: Session,
    space_id: uuid.UUID | None,
    object_type: str | None,
    status: str | None,
    limit: int,
    offset: int,
    tag: str | None = None,
    pinned: bool | None = None,
) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT o.object_id, o.space_id, s.name AS space_name, o.object_type, o.title,
                   o.owner_principal_id, o.status, o.current_version_no, o.created_at, o.updated_at,
                   o.tags, left(v.content_text, 280) AS content_preview,
                   EXISTS (
                       SELECT 1 FROM dsh.object_pins p
                       WHERE p.object_id = o.object_id AND p.principal_id = dsh.current_principal()
                   ) AS pinned
            FROM dsh.memory_objects o
            LEFT JOIN dsh.memory_spaces s ON s.space_id = o.space_id
            LEFT JOIN dsh.memory_object_versions v
                   ON v.object_id = o.object_id AND v.version_no = o.current_version_no
            WHERE (CAST(:space AS text) IS NULL OR o.space_id = CAST(:space AS uuid))
              AND (CAST(:type AS text) IS NULL OR o.object_type = CAST(:type AS text))
              AND (CAST(:status AS text) IS NULL OR o.status = CAST(:status AS text))
              AND (CAST(:tag AS text) IS NULL OR CAST(:tag AS text) = ANY (o.tags))
              AND (CAST(:pinned AS boolean) IS NULL OR CAST(:pinned AS boolean) = EXISTS (
                      SELECT 1 FROM dsh.object_pins p
                      WHERE p.object_id = o.object_id AND p.principal_id = dsh.current_principal()
                  ))
            ORDER BY o.updated_at DESC
            LIMIT :limit OFFSET :offset
            """
        ),
        {
            "space": str(space_id) if space_id else None,
            "type": object_type,
            "status": status,
            "tag": tag,
            "pinned": pinned,
            "limit": limit,
            "offset": offset,
        },
    ).mappings().all()
    return [dict(r) for r in rows]


def append_version(
    session: Session,
    actor: uuid.UUID,
    actor_type: str,
    object_id: uuid.UUID,
    payload: Any,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    fingerprint = common.payload_digest({"object_id": str(object_id), **payload.model_dump(mode="json")})
    cached = common.begin_idempotent(session, actor, idempotency_key, fingerprint)
    if cached is not None:
        return cached

    if not common.can_write(session, "OBJECT", object_id):
        raise error("NOT_AUTHORIZED", "当前主体不能修改该记忆对象", "CANNOT_ACCESS")

    locked = session.execute(
        text("SELECT current_version_no, status FROM dsh.memory_objects WHERE object_id = :id FOR UPDATE"),
        {"id": str(object_id)},
    ).mappings().first()
    if not locked:
        raise error("NOT_FOUND", "记忆对象不存在或不可见", "OBJECT-NOT-FOUND")
    if locked["status"] != "ACTIVE":
        raise error("CONFLICT", "对象处于非活动状态，不能追加版本", "INVALID_STATE")

    new_version = int(locked["current_version_no"]) + 1
    normalized, content_text = common.normalize_content(payload.content)
    _insert_version(session, actor, object_id, new_version, payload.content, content_text, payload.change_summary)
    session.execute(
        text(
            """
            UPDATE dsh.memory_objects
            SET current_version_no = :v,
                updated_at = now(),
                title = coalesce(:t, title)
            WHERE object_id = :id
            """
        ),
        {"v": new_version, "t": payload.title, "id": str(object_id)},
    )
    session.execute(
        text(
            """
            INSERT INTO dsh.memory_object_states(object_id, version_no, state_kind, source_ref)
            VALUES (:o, :v, 'SOURCE', :r)
            """
        ),
        {"o": str(object_id), "v": new_version, "r": f"principal:{actor}"},
    )
    if payload.tags is not None:
        session.execute(
            text("UPDATE dsh.memory_objects SET tags = :tags WHERE object_id = :id"),
            {"tags": list(payload.tags), "id": str(object_id)},
        )
    source_type = "AGENT_OUTPUT" if actor_type in ("AGENT", "PERSONA") else "USER_INPUT"
    _insert_provenance(session, actor, object_id, new_version, source_type, f"principal:{actor}", None,
                       payload.confidence)
    _auto_project(session, actor, object_id, new_version)

    common.audit(session, "memory_object.version_appended", actor, "OBJECT", object_id,
                 {"version_no": new_version, "content_hash": common.content_hash(normalized)})
    common.emit_outbox(session, "memory.object.updated", "OBJECT", object_id, {"version_no": new_version})
    result = get_object(session, object_id)
    common.finish_idempotent(session, actor, idempotency_key, result)
    return result


def list_versions(session: Session, object_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT version_id, object_id, version_no, content_hash, change_summary, created_by, created_at
            FROM dsh.memory_object_versions
            WHERE object_id = :id
            ORDER BY version_no DESC
            """
        ),
        {"id": str(object_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def get_version(session: Session, object_id: uuid.UUID, version_no: int) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT version_id, object_id, version_no, content, content_text, content_hash,
                   change_summary, created_by, created_at
            FROM dsh.memory_object_versions
            WHERE object_id = :id AND version_no = :v
            """
        ),
        {"id": str(object_id), "v": version_no},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "版本不存在或不可见", "VERSION-NOT-FOUND")
    return dict(row)


def archive_object(session: Session, actor: uuid.UUID, object_id: uuid.UUID) -> dict[str, Any]:
    if not common.can_admin(session, "OBJECT", object_id):
        raise error("NOT_AUTHORIZED", "需要对象管理权限", "CANNOT_ACCESS")
    session.execute(
        text("UPDATE dsh.memory_objects SET status = 'ARCHIVED', updated_at = now() WHERE object_id = :id"),
        {"id": str(object_id)},
    )
    common.audit(session, "memory_object.archived", actor, "OBJECT", object_id, {})
    common.emit_outbox(session, "memory.object.archived", "OBJECT", object_id, {})
    return get_object(session, object_id)


def publish_object(
    session: Session,
    actor: uuid.UUID,
    object_id: uuid.UUID,
    target_space_id: uuid.UUID,
    title: str | None,
) -> dict[str, Any]:
    """把私人记忆发布到项目空间：创建独立副本并保留来源关联（D8 规则）。"""
    source = get_object(session, object_id)
    if not common.can_write(session, "SPACE", target_space_id):
        raise error("NOT_AUTHORIZED", "当前主体不能写入目标空间", "SPACE-FORBIDDEN")
    if source["space_id"] == target_space_id:
        raise error("VALIDATION_FAILED", "源空间与目标空间相同", "SAME-SPACE")

    content = source["content"] or {}
    _, content_text = common.normalize_content(content)
    new_id = session.execute(
        text(
            """
            INSERT INTO dsh.memory_objects
                (space_id, object_type, title, owner_principal_id, current_version_no)
            VALUES (:s, :t, :title, :o, 1)
            RETURNING object_id
            """
        ),
        {
            "s": str(target_space_id),
            "t": source["object_type"],
            "title": title or source["title"],
            "o": str(actor),
        },
    ).scalar_one()
    _insert_version(session, actor, new_id, 1, content, content_text, "从私人记忆发布")
    session.execute(
        text(
            """
            INSERT INTO dsh.memory_object_states(object_id, version_no, state_kind, source_ref)
            VALUES (:o, 1, 'PUBLISHED', :r)
            """
        ),
        {"o": str(new_id), "r": f"object:{object_id}:v{source['current_version_no']}"},
    )
    _insert_provenance(
        session, actor, new_id, 1, "PUBLICATION",
        f"object:{object_id}:v{source['current_version_no']}",
        source["content_text"][:500] if source["content_text"] else None, None,
    )
    session.execute(
        text(
            """
            INSERT INTO dsh.memory_relations(from_object_id, to_object_id, relation_type, created_by)
            VALUES (:f, :t, 'DERIVED_FROM', :b)
            """
        ),
        {"f": str(new_id), "t": str(object_id), "b": str(actor)},
    )
    _auto_project(session, actor, new_id, 1)
    common.audit(session, "memory_object.published", actor, "OBJECT", new_id,
                 {"source_object_id": str(object_id), "target_space_id": str(target_space_id)})
    common.emit_outbox(session, "memory.object.published", "OBJECT", new_id,
                       {"source_object_id": str(object_id)})
    return get_object(session, new_id)


def create_relation(
    session: Session,
    actor: uuid.UUID,
    from_object_id: uuid.UUID,
    to_object_id: uuid.UUID,
    relation_type: str,
) -> dict[str, Any]:
    if from_object_id == to_object_id:
        raise error("VALIDATION_FAILED", "关系两端不能是同一对象", "RELATION-SELF")
    if not common.can_write(session, "OBJECT", from_object_id):
        raise error("NOT_AUTHORIZED", "不能在无权写入的对象上建立关系", "CANNOT_ACCESS")
    if not common.can_read(session, "OBJECT", to_object_id):
        raise error("NOT_FOUND", "目标对象不存在或不可见", "OBJECT-NOT-FOUND")
    row = session.execute(
        text(
            """
            INSERT INTO dsh.memory_relations(from_object_id, to_object_id, relation_type, created_by)
            VALUES (:f, :t, :r, :b)
            RETURNING relation_id, from_object_id, to_object_id, relation_type, status, created_at
            """
        ),
        {"f": str(from_object_id), "t": str(to_object_id), "r": relation_type, "b": str(actor)},
    ).mappings().one()
    common.audit(session, "memory_relation.created", actor, "RELATION", row["relation_id"],
                 {"from": str(from_object_id), "to": str(to_object_id), "type": relation_type})
    return dict(row)


def list_relations(session: Session, object_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT r.relation_id, r.from_object_id, r.to_object_id, r.relation_type, r.status,
                   r.created_at,
                   coalesce(fo.title, '(无权限)') AS from_title,
                   coalesce(tor.title, '(无权限)') AS to_title
            FROM dsh.memory_relations r
            LEFT JOIN dsh.memory_objects fo ON fo.object_id = r.from_object_id
            LEFT JOIN dsh.memory_objects tor ON tor.object_id = r.to_object_id
            WHERE (r.from_object_id = :id OR r.to_object_id = :id) AND r.status = 'ACTIVE'
            ORDER BY r.created_at DESC
            """
        ),
        {"id": str(object_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def remove_relation(session: Session, actor: uuid.UUID, relation_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT from_object_id FROM dsh.memory_relations
            WHERE relation_id = :id AND status = 'ACTIVE'
            """
        ),
        {"id": str(relation_id)},
    ).scalar_one_or_none()
    if not row:
        raise error("NOT_FOUND", "关系不存在", "RELATION-NOT-FOUND")
    if not common.can_admin(session, "OBJECT", row):
        raise error("NOT_AUTHORIZED", "需要对象管理权限", "CANNOT_ACCESS")
    session.execute(
        text(
            """
            UPDATE dsh.memory_relations SET status = 'REMOVED'
            WHERE relation_id = :id
            """
        ),
        {"id": str(relation_id)},
    )
    common.audit(session, "memory_relation.removed", actor, "RELATION", relation_id, {})
    return {"relation_id": str(relation_id), "status": "REMOVED"}


def add_provenance(
    session: Session,
    actor: uuid.UUID,
    object_id: uuid.UUID,
    payload: Any,
) -> dict[str, Any]:
    obj = get_object(session, object_id)
    if not common.can_write(session, "OBJECT", object_id):
        raise error("NOT_AUTHORIZED", "不能在无权写入的对象上追加溯源", "CANNOT_ACCESS")
    _insert_provenance(
        session, actor, object_id, obj["current_version_no"], payload.source_type,
        payload.source_ref, payload.source_excerpt, payload.confidence,
    )
    common.audit(session, "provenance.recorded", actor, "OBJECT", object_id,
                 {"source_type": payload.source_type, "source_ref": payload.source_ref})
    return {"object_id": str(object_id), "version_no": obj["current_version_no"]}


def list_provenance(session: Session, object_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT provenance_id, object_id, version_no, source_type, source_ref,
                   source_excerpt, confidence, recorded_by, recorded_at
            FROM dsh.provenance_records
            WHERE object_id = :id
            ORDER BY recorded_at DESC
            """
        ),
        {"id": str(object_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def access_factors(session: Session, kind: str, resource_id: uuid.UUID) -> dict[str, Any]:
    """为访问决策返回可解释的判定因子。"""
    if kind == "OBJECT":
        row = session.execute(
            text(
                """
                SELECT o.object_id, o.owner_principal_id, o.space_id, o.status,
                       s.space_type, s.status AS space_status
                FROM dsh.memory_objects o
                LEFT JOIN dsh.memory_spaces s ON s.space_id = o.space_id
                WHERE o.object_id = :id
                """
            ),
            {"id": str(resource_id)},
        ).mappings().first()
        if not row:
            return {"exists": False}
        factors = dict(row)
        factors["role"] = session.execute(
            text(
                """
                SELECT role FROM dsh.space_memberships
                WHERE space_id = :s AND principal_id = dsh.current_principal()
                """
            ),
            {"s": str(row["space_id"])},
        ).scalar_one_or_none()
        factors["grant_permissions"] = session.execute(
            text(
                """
                SELECT coalesce(array_agg(DISTINCT p), ARRAY[]::text[])
                FROM dsh.share_grants g, unnest(g.permissions) AS p
                WHERE g.resource_kind = 'OBJECT' AND g.resource_id = :id
                  AND g.grantee_principal_id = dsh.current_principal()
                  AND g.status = 'ACTIVE' AND (g.expires_at IS NULL OR g.expires_at > now())
                """
            ),
            {"id": str(resource_id)},
        ).scalar() or []
        factors["exists"] = True
        return factors

    row = session.execute(
        text(
            """
            SELECT space_id, owner_principal_id, space_type, status
            FROM dsh.memory_spaces WHERE space_id = :id
            """
        ),
        {"id": str(resource_id)},
    ).mappings().first()
    if not row:
        return {"exists": False}
    factors = dict(row)
    factors["role"] = session.execute(
        text(
            """
            SELECT role FROM dsh.space_memberships
            WHERE space_id = :s AND principal_id = dsh.current_principal()
            """
        ),
        {"s": str(resource_id)},
    ).scalar_one_or_none()
    factors["grant_permissions"] = session.execute(
        text(
            """
            SELECT coalesce(array_agg(DISTINCT p), ARRAY[]::text[])
            FROM dsh.share_grants g, unnest(g.permissions) AS p
            WHERE g.resource_kind = 'SPACE' AND g.resource_id = :id
              AND g.grantee_principal_id = dsh.current_principal()
              AND g.status = 'ACTIVE' AND (g.expires_at IS NULL OR g.expires_at > now())
            """
        ),
        {"id": str(resource_id)},
    ).scalar() or []
    factors["exists"] = True
    return factors


def list_tags(session: Session, space_id: uuid.UUID | None = None, limit: int = 100) -> list[dict[str, Any]]:
    """标签总览：聚合当前主体可见对象的标签及使用次数。"""
    rows = session.execute(
        text(
            """
            SELECT tag, count(*) AS object_count, max(o.updated_at) AS last_updated
            FROM dsh.memory_objects o
            CROSS JOIN LATERAL unnest(o.tags) AS tag
            WHERE o.status <> 'PURGED'
              AND dsh.can_read_object(o.object_id)
              AND (CAST(:space AS text) IS NULL OR o.space_id = CAST(:space AS uuid))
            GROUP BY tag
            ORDER BY object_count DESC, tag ASC
            LIMIT :limit
            """
        ),
        {"space": str(space_id) if space_id else None, "limit": limit},
    ).mappings().all()
    return [
        {
            "tag": row["tag"],
            "object_count": row["object_count"],
            "last_updated": row["last_updated"].isoformat(),
        }
        for row in rows
    ]


def list_pins(session: Session, principal_id: uuid.UUID) -> list[dict[str, Any]]:
    """当前主体收藏的记忆对象（收藏属于个人，不影响他人）。"""
    rows = session.execute(
        text(
            """
            SELECT o.object_id, o.space_id, s.name AS space_name, o.object_type, o.title,
                   o.status, o.current_version_no, o.tags, o.updated_at,
                   p.created_at AS pinned_at
            FROM dsh.object_pins p
            JOIN dsh.memory_objects o ON o.object_id = p.object_id
            LEFT JOIN dsh.memory_spaces s ON s.space_id = o.space_id
            WHERE p.principal_id = :p AND o.status <> 'PURGED'
            ORDER BY p.created_at DESC
            """
        ),
        {"p": str(principal_id)},
    ).mappings().all()
    return [dict(row) for row in rows]


def set_pin(session: Session, actor: uuid.UUID, object_id: uuid.UUID, pinned: bool) -> dict[str, Any]:
    if not common.can_read(session, "OBJECT", object_id):
        raise error("NOT_FOUND", "记忆对象不存在或不可见", "OBJECT-NOT-FOUND")
    if pinned:
        session.execute(
            text(
                """
                INSERT INTO dsh.object_pins(principal_id, object_id)
                VALUES (:p, :o)
                ON CONFLICT DO NOTHING
                """
            ),
            {"p": str(actor), "o": str(object_id)},
        )
    else:
        session.execute(
            text("DELETE FROM dsh.object_pins WHERE principal_id = :p AND object_id = :o"),
            {"p": str(actor), "o": str(object_id)},
        )
    common.audit(
        session,
        "object.pin.updated",
        actor,
        "OBJECT",
        object_id,
        {"pinned": pinned},
    )
    return {"object_id": str(object_id), "pinned": pinned}
