"""D4 记忆操作：变更提议（PROPOSE/APPROVE）与导入导出。"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import error
from ..schemas import ObjectCreate, ObjectUpdate
from . import common, objects


def propose(
    session: Session, actor: uuid.UUID, actor_type: str, object_id: uuid.UUID, payload: Any
) -> dict[str, Any]:
    objects.get_object(session, object_id)
    if not common.can_read(session, "OBJECT", object_id):
        raise error("NOT_AUTHORIZED", "没有读取该对象的权限", "CANNOT_ACCESS")
    row = session.execute(
        text(
            """
            INSERT INTO dsh.memory_proposals
                (object_id, proposed_by, title, content, change_summary)
            VALUES (:o, :by, :t, CAST(:c AS jsonb), :s)
            RETURNING proposal_id, object_id, proposed_by, title, content, change_summary,
                      status, created_at
            """
        ),
        {
            "o": str(object_id),
            "by": str(actor),
            "t": payload.title,
            "c": _content_json(payload.content),
            "s": payload.change_summary,
        },
    ).mappings().one()
    common.audit(session, "memory.change_proposed", actor, "OBJECT", object_id,
                 {"proposal_id": str(row["proposal_id"]), "proposed_by_type": actor_type})
    common.emit_outbox(session, "memory.change.proposed", "OBJECT", object_id,
                       {"proposal_id": str(row["proposal_id"])})
    return dict(row)


def _content_json(content: Any) -> str:
    normalized, _ = common.normalize_content(content)
    return json.dumps(normalized, ensure_ascii=False, default=str)


def list_proposals(
    session: Session, object_id: uuid.UUID, status: str | None = None
) -> list[dict[str, Any]]:
    objects.get_object(session, object_id)
    rows = session.execute(
        text(
            """
            SELECT proposal_id, object_id, proposed_by, title, change_summary, status,
                   reviewed_by, review_note, created_at, decided_at
            FROM dsh.memory_proposals
            WHERE object_id = :o
              AND (CAST(:s AS text) IS NULL OR status = CAST(:s AS text))
            ORDER BY created_at DESC
            """
        ),
        {"o": str(object_id), "s": status},
    ).mappings().all()
    return [dict(r) for r in rows]


def decide(
    session: Session, actor: uuid.UUID, actor_type: str, proposal_id: uuid.UUID, payload: Any
) -> dict[str, Any]:
    probe = session.execute(
        text(
            """
            SELECT proposal_id, object_id, title, content, change_summary, status
            FROM dsh.memory_proposals WHERE proposal_id = :p
            """
        ),
        {"p": str(proposal_id)},
    ).mappings().first()
    if not probe:
        raise error("NOT_FOUND", "变更提议不存在或不可见", "PROPOSAL-NOT-FOUND")
    if not common.can_admin(session, "OBJECT", probe["object_id"]):
        raise error("NOT_AUTHORIZED", "只有对象管理者可以裁决变更提议", "CANNOT_ACCESS")

    # 校验通过后再加行锁，避免非管理者因 UPDATE 策略拿不到行而误报 404
    row = session.execute(
        text(
            """
            SELECT proposal_id, object_id, title, content, change_summary, status
            FROM dsh.memory_proposals WHERE proposal_id = :p
            FOR UPDATE
            """
        ),
        {"p": str(proposal_id)},
    ).mappings().one()
    if row["status"] != "PENDING":
        raise error("CONFLICT", "该提议已被裁决", "PROPOSAL-DECIDED")

    version_no: int | None = None
    if payload.approve:
        update = ObjectUpdate(
            title=row["title"],
            content=row["content"],
            change_summary=row["change_summary"] or f"proposal:{proposal_id}",
        )
        updated = objects.append_version(session, actor, actor_type, row["object_id"], update)
        version_no = updated["current_version_no"]

    session.execute(
        text(
            """
            UPDATE dsh.memory_proposals
            SET status = :s, reviewed_by = :by, review_note = :n, decided_at = now()
            WHERE proposal_id = :p
            """
        ),
        {
            "s": "APPROVED" if payload.approve else "REJECTED",
            "by": str(actor),
            "n": payload.note,
            "p": str(proposal_id),
        },
    )
    common.audit(
        session,
        "memory.change_approved" if payload.approve else "memory.change_rejected",
        actor,
        "OBJECT",
        row["object_id"],
        {"proposal_id": str(proposal_id), "version_no": version_no, "note": payload.note},
    )
    return {
        "proposal_id": str(proposal_id),
        "object_id": str(row["object_id"]),
        "status": "APPROVED" if payload.approve else "REJECTED",
        "version_no": version_no,
        "review_note": payload.note,
    }


def export_objects(
    session: Session, actor: uuid.UUID, space_id: uuid.UUID | None, limit: int
) -> dict[str, Any]:
    rows = session.execute(
        text(
            """
            SELECT o.object_id, o.space_id, o.object_type, o.title, o.tags, o.current_version_no,
                   v.content, v.change_summary
            FROM dsh.memory_objects o
            JOIN dsh.memory_object_versions v
              ON v.object_id = o.object_id AND v.version_no = o.current_version_no
            WHERE o.status = 'ACTIVE'
              AND (CAST(:space AS text) IS NULL OR o.space_id = CAST(:space AS uuid))
            ORDER BY o.updated_at DESC
            LIMIT :limit
            """
        ),
        {"space": str(space_id) if space_id else None, "limit": limit},
    ).mappings().all()
    items = [dict(r) for r in rows]
    common.audit(session, "memory.exported", actor, "QUERY", None,
                 {"count": len(items), "space_id": str(space_id) if space_id else None})
    return {
        "exported_at": datetime.now(UTC).isoformat(),
        "space_id": str(space_id) if space_id else None,
        "count": len(items),
        "objects": items,
    }


def import_objects(session: Session, actor: uuid.UUID, actor_type: str, payload: Any) -> dict[str, Any]:
    created: list[dict[str, Any]] = []
    for item in payload.items:
        obj = objects.create_object(
            session,
            actor,
            actor_type,
            ObjectCreate(
                space_id=item.space_id,
                object_type=item.object_type,
                title=item.title,
                content=item.content,
                tags=item.tags,
                change_summary=item.change_summary or "imported",
            ),
        )
        created.append({"object_id": obj["object_id"], "title": obj["title"]})
    common.audit(session, "memory.imported", actor, "SPACE", None,
                 {"count": len(created), "titles": [item["title"] for item in created][:20]})
    return {"created": len(created), "items": created}
