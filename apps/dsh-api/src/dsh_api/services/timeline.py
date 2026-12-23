"""D3/D10 时间流与每日笔记：按本地时区聚合自然日，并提供日记对象的 get-or-create。"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import settings
from ..errors import error
from ..schemas import ObjectCreate
from . import objects

DAILY_TAG = "daily"


def daily_tag(day: date) -> str:
    return f"daily-{day.isoformat()}"


def _default_space(session: Session) -> uuid.UUID:
    """优先选本人可写的私人空间，其次任意可写空间。"""
    space_id = session.execute(
        text(
            """
            SELECT s.space_id
            FROM dsh.memory_spaces s
            WHERE s.status = 'ACTIVE' AND dsh.can_write_space(s.space_id)
            ORDER BY (s.space_type = 'PRIVATE') DESC, s.created_at
            LIMIT 1
            """
        )
    ).scalar_one_or_none()
    if not space_id:
        raise error(
            "VALIDATION_FAILED",
            "没有可写入的记忆空间，请先创建空间或显式传 space_id",
            "DAILY-NO-SPACE",
        )
    return space_id


def find_daily_note(session: Session, principal_id: uuid.UUID, day: date) -> dict[str, Any] | None:
    object_id = session.execute(
        text(
            """
            SELECT o.object_id
            FROM dsh.memory_objects o
            WHERE CAST(:tag AS text) = ANY (o.tags)
              AND o.owner_principal_id = :p
              AND o.status <> 'PURGED'
              AND dsh.can_read_object(o.object_id)
            ORDER BY o.created_at
            LIMIT 1
            """
        ),
        {"tag": daily_tag(day), "p": str(principal_id)},
    ).scalar_one_or_none()
    return objects.get_object(session, object_id) if object_id else None


def ensure_daily_note(
    session: Session,
    principal_id: uuid.UUID,
    actor_type: str,
    day: date,
    space_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    existing = find_daily_note(session, principal_id, day)
    if existing is not None:
        return {"date": day.isoformat(), "created": False, "object": existing}
    target = space_id or _default_space(session)
    payload = ObjectCreate(
        space_id=target,
        object_type="NOTE",
        title=f"{day.isoformat()} 每日笔记",
        content={"text": ""},
        change_summary=f"创建 {day.isoformat()} 每日笔记",
        tags=[DAILY_TAG, daily_tag(day)],
    )
    created = objects.create_object(session, principal_id, actor_type, payload)
    return {"date": day.isoformat(), "created": True, "object": created}


def timeline(
    session: Session,
    start: date,
    end: date,
    space_id: uuid.UUID | None = None,
    object_type: str | None = None,
    limit: int = 500,
) -> dict[str, Any]:
    """按自然日聚合当前主体可见对象的创建/更新数量，并返回区间内的对象清单。"""
    if end < start:
        raise error("VALIDATION_FAILED", "end 不能早于 start", "TIMELINE-RANGE")
    timezone = settings.dsh_timezone
    rows = session.execute(
        text(
            """
            SELECT o.object_id, o.title, o.object_type, o.status, o.space_id,
                   s.name AS space_name, o.tags, o.created_at, o.updated_at,
                   (o.created_at AT TIME ZONE CAST(:tz AS text))::date AS created_day,
                   (o.updated_at AT TIME ZONE CAST(:tz AS text))::date AS updated_day,
                   left(v.content_text, 200) AS content_preview
            FROM dsh.memory_objects o
            JOIN dsh.memory_spaces s ON s.space_id = o.space_id
            LEFT JOIN dsh.memory_object_versions v
                   ON v.object_id = o.object_id AND v.version_no = o.current_version_no
            WHERE o.status <> 'PURGED'
              AND s.status <> 'DELETED'
              AND dsh.can_read_object(o.object_id)
              AND (CAST(:space AS text) IS NULL OR o.space_id = CAST(:space AS uuid))
              AND (CAST(:type AS text) IS NULL OR o.object_type = CAST(:type AS text))
              AND (
                    (o.created_at AT TIME ZONE CAST(:tz AS text))::date
                        BETWEEN CAST(:start AS date) AND CAST(:end AS date)
                 OR (o.updated_at AT TIME ZONE CAST(:tz AS text))::date
                        BETWEEN CAST(:start AS date) AND CAST(:end AS date)
              )
            ORDER BY o.updated_at DESC
            LIMIT :limit
            """
        ),
        {
            "tz": timezone,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "space": str(space_id) if space_id else None,
            "type": object_type,
            "limit": min(max(limit, 1), 2000),
        },
    ).mappings().all()

    days: dict[str, dict[str, Any]] = {}
    cursor = start
    while cursor <= end:
        days[cursor.isoformat()] = {"date": cursor.isoformat(), "created": 0, "updated": 0}
        cursor += timedelta(days=1)

    items: list[dict[str, Any]] = []
    for row in rows:
        created_day = row["created_day"].isoformat()
        updated_day = row["updated_day"].isoformat()
        if created_day in days:
            days[created_day]["created"] += 1
        if updated_day in days:
            days[updated_day]["updated"] += 1
        items.append(
            {
                "object_id": str(row["object_id"]),
                "title": row["title"],
                "object_type": row["object_type"],
                "status": row["status"],
                "space_id": str(row["space_id"]),
                "space_name": row["space_name"],
                "tags": list(row["tags"] or []),
                "created_at": row["created_at"].isoformat(),
                "updated_at": row["updated_at"].isoformat(),
                "created_day": created_day,
                "updated_day": updated_day,
                "content_preview": row["content_preview"] or "",
                "is_daily": DAILY_TAG in (row["tags"] or []),
            }
        )

    return {
        "timezone": timezone,
        "from": start.isoformat(),
        "to": end.isoformat(),
        "days": list(days.values()),
        "items": items,
        "total": len(items),
    }
