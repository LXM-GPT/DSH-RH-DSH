"""AI 记忆观察室：Agent 归属、观察室元数据、记忆星图与 Persona 授权门禁。"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import AppError, error
from . import common, objects, retrieval

logger = logging.getLogger(__name__)

PERSONA_MESSAGE = "此记忆尚未获得 Persona 授权。"


def claim(session: Session, actor: uuid.UUID, agent_id: uuid.UUID) -> dict[str, Any]:
    """首次接入授权：人类认领一个尚无归属的 Agent，建立后续观察室归属。"""
    actor_type = session.execute(
        text("SELECT principal_type FROM dsh.principals WHERE principal_id = :a"),
        {"a": str(actor)},
    ).scalar_one_or_none()
    if actor_type != "HUMAN":
        raise error("NOT_AUTHORIZED", "只有人类可以认领 Agent", "AGENT-CLAIM-HUMAN")
    row = session.execute(
        text(
            """
            SELECT principal_id, principal_type, display_name, status
            FROM dsh.principal_directory_card(:a)
            """
        ),
        {"a": str(agent_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "Agent 不存在", "AGENT-NOT-FOUND")
    if row["principal_type"] not in ("AGENT", "PERSONA"):
        raise error("VALIDATION_FAILED", "只能认领 AGENT / PERSONA 主体", "AGENT-TYPE")
    existing = session.execute(
        text("SELECT dsh.agent_owner_of(:a)"),
        {"a": str(agent_id)},
    ).scalar_one_or_none()
    if existing and str(existing) != str(actor):
        raise error("CONFLICT", "该 Agent 已归属其他人类用户", "AGENT-ALREADY-OWNED")
    session.execute(
        text(
            """
            INSERT INTO dsh.agent_owners(agent_principal_id, owner_principal_id)
            VALUES (:a, :o)
            ON CONFLICT (agent_principal_id) DO UPDATE SET owner_principal_id = EXCLUDED.owner_principal_id
            """
        ),
        {"a": str(agent_id), "o": str(actor)},
    )
    common.audit(session, "agent.claimed", actor, "PRINCIPAL", agent_id, {"owner": str(actor)})
    return {"agent_id": str(agent_id), "owner_principal_id": str(actor), "claimed": True}


def list_my_agents(session: Session, owner: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT o.agent_principal_id, p.display_name, p.status, p.created_at, o.created_at AS owner_since
            FROM dsh.agent_owners o
            JOIN dsh.principals p ON p.principal_id = o.agent_principal_id
            WHERE o.owner_principal_id = :me
            ORDER BY o.created_at DESC
            """
        ),
        {"me": str(owner)},
    ).mappings().all()
    items: list[dict[str, Any]] = []
    for row in rows:
        summary = _observatory(session, row["agent_principal_id"])
        items.append(
            {
                "agent_id": str(row["agent_principal_id"]),
                "display_name": row["display_name"],
                "status": row["status"],
                "created_at": row["created_at"].isoformat(),
                "owner_since": row["owner_since"].isoformat() if row["owner_since"] else None,
                "object_count": summary.get("object_count", 0),
                "space_count": summary.get("space_count", 0),
                "relation_count": summary.get("relation_count", 0),
                "daily_count": summary.get("daily_count", 0),
                "last_updated_at": summary.get("last_updated_at"),
                "last_organized_at": summary.get("last_organized_at"),
            }
        )
    return items


def _observatory(session: Session, agent_id: uuid.UUID) -> dict[str, Any]:
    data = session.execute(
        text("SELECT dsh.agent_observatory(:a)"), {"a": str(agent_id)}
    ).scalar_one()
    result = dict(data or {})
    if result.get("authorized"):
        job = session.execute(
            text("SELECT dsh.agent_last_job(:a)"), {"a": str(agent_id)}
        ).scalar_one_or_none()
        result["last_job"] = job
    return result


def observatory(session: Session, agent_id: uuid.UUID) -> dict[str, Any]:
    data = _observatory(session, agent_id)
    if not data.get("authorized"):
        raise error("NOT_FOUND", "Agent 不存在或不属于你", "AGENT-NOT-FOUND")
    return data


def memory_map(session: Session, agent_id: uuid.UUID, limit: int) -> dict[str, Any]:
    data = session.execute(
        text("SELECT dsh.agent_memory_map(:a, :l)"),
        {"a": str(agent_id), "l": min(max(limit, 1), 2000)},
    ).scalar_one()
    if not data or not data.get("authorized"):
        raise error("NOT_FOUND", "Agent 不存在或不属于你", "AGENT-NOT-FOUND")
    return data


def memory_card(session: Session, agent_id: uuid.UUID, object_id: uuid.UUID) -> dict[str, Any]:
    """观察室点击：有 Persona 授权才返回正文，否则 403 PERSONA-GRANT-REQUIRED。"""
    preview = session.execute(
        text("SELECT dsh.agent_object_preview(:a, :o)"),
        {"a": str(agent_id), "o": str(object_id)},
    ).scalar_one()
    if not preview or not preview.get("authorized"):
        raise error("NOT_FOUND", "Agent 不存在或不属于你", "AGENT-NOT-FOUND")
    if not preview.get("belongs"):
        raise error("NOT_FOUND", "该记忆不属于这个 Agent", "AGENT-OBJECT-NOT-FOUND")
    if common.can_read(session, "OBJECT", object_id):
        return {"access": "GRANTED", "meta": preview, "object": objects.get_object(session, object_id)}
    raise AppError("NOT_AUTHORIZED", PERSONA_MESSAGE, 403, "PERSONA-GRANT-REQUIRED")


def organize(session: Session, actor: uuid.UUID, agent_id: uuid.UUID) -> dict[str, Any]:
    """Agent 自主整理：重建自有空间的检索投影，并记录整理任务完成时间。"""
    if str(actor) != str(agent_id):
        raise error("NOT_AUTHORIZED", "只有 Agent 自己能触发记忆整理", "AGENT-SELF-ONLY")
    actor_type = session.execute(
        text("SELECT principal_type FROM dsh.principals WHERE principal_id = :a"),
        {"a": str(actor)},
    ).scalar_one()
    if actor_type not in ("AGENT", "PERSONA"):
        raise error("NOT_AUTHORIZED", "只有 Agent 自己能触发记忆整理", "AGENT-SELF-ONLY")
    spaces = session.execute(
        text(
            """
            SELECT space_id, name FROM dsh.memory_spaces
            WHERE owner_principal_id = :a AND status = 'ACTIVE'
            ORDER BY created_at
            """
        ),
        {"a": str(agent_id)},
    ).mappings().all()

    projected = 0
    skipped: list[dict[str, str]] = []
    for space in spaces:
        try:
            with session.begin_nested():
                result = retrieval.rebuild_space_embeddings(
                    session,
                    actor,
                    space["space_id"],
                    allow_embedding_failure=True,
                )
            projected += int(result.get("rebuilt", 0))
            for item in result.get("skipped", []):
                skipped.append(
                    {
                        "space_id": str(space["space_id"]),
                        "reason": f"object:{item.get('object_id')}:{item.get('reason')}",
                    }
                )
        except AppError as exc:
            skipped.append(
                {
                    "space_id": str(space["space_id"]),
                    "reason": exc.constraint or exc.error_code,
                }
            )
        except Exception:  # noqa: BLE001 - 单个空间失败不污染整个整理事务
            logger.exception("agent organize space failed space=%s", space["space_id"])
            skipped.append({"space_id": str(space["space_id"]), "reason": "INTERNAL_ERROR"})

    object_count = session.execute(
        text(
            """
            SELECT count(*) FROM dsh.memory_objects o
            JOIN dsh.memory_spaces s ON s.space_id = o.space_id
            WHERE s.owner_principal_id = :a AND s.status = 'ACTIVE' AND o.status <> 'PURGED'
            """
        ),
        {"a": str(agent_id)},
    ).scalar_one()
    duplicate_groups = session.execute(
        text(
            """
            SELECT count(*) FROM (
                SELECT v.content_hash
                FROM dsh.memory_objects o
                JOIN dsh.memory_spaces s ON s.space_id = o.space_id
                JOIN dsh.memory_object_versions v
                  ON v.object_id = o.object_id AND v.version_no = o.current_version_no
                WHERE s.owner_principal_id = :a AND s.status = 'ACTIVE' AND o.status <> 'PURGED'
                GROUP BY v.content_hash
                HAVING count(*) > 1
            ) duplicated
            """
        ),
        {"a": str(agent_id)},
    ).scalar_one()
    stale_objects = session.execute(
        text(
            """
            SELECT count(*) FROM dsh.memory_objects o
            JOIN dsh.memory_spaces s ON s.space_id = o.space_id
            WHERE s.owner_principal_id = :a AND s.status = 'ACTIVE' AND o.status <> 'PURGED'
              AND o.updated_at < now() - interval '90 days'
            """
        ),
        {"a": str(agent_id)},
    ).scalar_one()
    daily_days = session.execute(
        text(
            """
            SELECT count(DISTINCT tag) FROM dsh.memory_objects o
            JOIN dsh.memory_spaces s ON s.space_id = o.space_id
            CROSS JOIN LATERAL unnest(o.tags) AS tag
            WHERE s.owner_principal_id = :a AND s.status = 'ACTIVE' AND o.status <> 'PURGED'
              AND tag LIKE 'daily-%'
            """
        ),
        {"a": str(agent_id)},
    ).scalar_one()

    summary = {
        "spaces": len(spaces),
        "objects": int(object_count),
        "daily_days": int(daily_days),
        "duplicate_groups": int(duplicate_groups),
        "stale_objects": int(stale_objects),
        "segments_projected": projected,
        "skipped": skipped,
    }
    row = session.execute(
        text(
            """
            INSERT INTO dsh.agent_memory_jobs
                (agent_principal_id, kind, status, summary, finished_at, created_by)
            VALUES (:a, 'ORGANIZE', 'COMPLETED', CAST(:s AS jsonb), now(), :c)
            RETURNING job_id, status, summary, started_at, finished_at
            """
        ),
        {"a": str(agent_id), "s": json.dumps(summary, ensure_ascii=False), "c": str(actor)},
    ).mappings().one()
    common.audit(session, "agent.memory.organized", actor, "PRINCIPAL", agent_id, summary)
    return dict(row)
