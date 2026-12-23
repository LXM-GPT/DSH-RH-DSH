"""D11 删除编排：DeletionRequest → Plan → Execute → Verify 四阶段。"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import settings
from ..errors import error
from . import common

logger = logging.getLogger(__name__)


def _purge_asset_files(assets: list[dict[str, Any]]) -> None:
    """删除附件内容：本地文件直接 unlink，对象存储走 S3 DeleteObject（尽力而为）。"""
    root = Path(settings.dsh_asset_dir).resolve()
    for asset in assets:
        bucket = str(asset.get("bucket") or "")
        object_key = str(asset.get("object_key") or "")
        if not object_key:
            continue
        if bucket == "local":
            target = (root / object_key).resolve()
            if target != root and root in target.parents:
                try:
                    target.unlink(missing_ok=True)
                except OSError:
                    logger.warning("asset file delete failed path=%s", target)
            else:
                logger.warning("skip unsafe asset path key=%s", object_key)
            continue
        try:
            import boto3
            from botocore.config import Config

            client = boto3.client(
                "s3",
                endpoint_url=settings.s3_endpoint,
                region_name=settings.s3_region,
                aws_access_key_id=settings.s3_access_key,
                aws_secret_access_key=settings.s3_secret_key,
                config=Config(
                    s3={
                        "addressing_style": "path"
                        if settings.s3_use_path_style
                        else "auto"
                    }
                ),
            )
            client.delete_object(Bucket=bucket, Key=object_key)
        except Exception:  # noqa: BLE001 - 存储删除失败记录后继续数据库擦除
            logger.exception("s3 asset delete failed bucket=%s key=%s", bucket, object_key)


def _load_request(session: Session, request_id: uuid.UUID, expected: tuple[str, ...]) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT request_id, requester_principal_id, target_kind, target_id, reason, status,
                   created_at, started_at, completed_at
            FROM dsh.deletion_requests WHERE request_id = :id FOR UPDATE
            """
        ),
        {"id": str(request_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "删除请求不存在", "DELETION-NOT-FOUND")
    if row["status"] not in expected:
        raise error("CONFLICT", f"当前状态 {row['status']} 不允许该操作", "INVALID_STATE")
    return dict(row)


def create_request(
    session: Session,
    actor: uuid.UUID,
    target_kind: str,
    target_id: uuid.UUID,
    reason: str | None,
) -> dict[str, Any]:
    if not common.can_admin(session, target_kind, target_id):
        raise error("NOT_AUTHORIZED", "需要目标资源的管理权限才能发起删除", "CANNOT_ACCESS")
    row = session.execute(
        text(
            """
            INSERT INTO dsh.deletion_requests(requester_principal_id, target_kind, target_id, reason)
            VALUES (:p, :kind, :tid, :reason)
            RETURNING request_id, requester_principal_id, target_kind, target_id, reason, status, created_at
            """
        ),
        {"p": str(actor), "kind": target_kind, "tid": str(target_id), "reason": reason},
    ).mappings().one()
    common.audit(session, "deletion.requested", actor, "DELETION", row["request_id"],
                 {"target_kind": target_kind, "target_id": str(target_id), "reason": reason})
    return dict(row)


def plan(session: Session, actor: uuid.UUID, request_id: uuid.UUID) -> dict[str, Any]:
    request = _load_request(session, request_id, ("REQUESTED",))
    if request["target_kind"] == "OBJECT":
        actions = [
            "TOMBSTONE_OBJECT", "SCRUB_VERSIONS", "PURGE_SEGMENTS", "PURGE_EMBEDDINGS",
            "PURGE_DERIVED_DATA", "RECORD_AUDIT",
        ]
    else:
        actions = [
            "TOMBSTONE_OBJECT", "SCRUB_VERSIONS", "PURGE_SEGMENTS", "PURGE_EMBEDDINGS",
            "ARCHIVE_SPACE", "PURGE_DERIVED_DATA", "RECORD_AUDIT",
        ]

    items = []
    for action in actions:
        item = session.execute(
            text(
                """
                INSERT INTO dsh.deletion_plan_items(request_id, action)
                VALUES (:r, :a)
                RETURNING plan_item_id, action, status
                """
            ),
            {"r": str(request_id), "a": action},
        ).mappings().one()
        items.append(dict(item))
    session.execute(
        text("UPDATE dsh.deletion_requests SET status = 'PLANNED' WHERE request_id = :id"),
        {"id": str(request_id)},
    )
    common.audit(session, "deletion.planned", actor, "DELETION", request_id, {"actions": actions})
    return {"request_id": str(request_id), "status": "PLANNED", "items": items}


def _object_scope_ids(session: Session, target_kind: str, target_id: uuid.UUID) -> list[uuid.UUID]:
    if target_kind == "OBJECT":
        return [target_id]
    rows = session.execute(
        text("SELECT object_id FROM dsh.memory_objects WHERE space_id = :s AND status <> 'PURGED'"),
        {"s": str(target_id)},
    ).scalars().all()
    return list(rows)


def execute(session: Session, actor: uuid.UUID, request_id: uuid.UUID) -> dict[str, Any]:
    request = _load_request(session, request_id, ("PLANNED",))
    target_kind = request["target_kind"]
    target_id = request["target_id"]
    object_ids = _object_scope_ids(session, target_kind, target_id)
    counts = {
        "objects": 0,
        "versions": 0,
        "segments": 0,
        "embeddings": 0,
        "assets": 0,
        "proposals": 0,
        "provenance": 0,
        "idempotency": 0,
        "relations": 0,
        "pins": 0,
        "collection_items": 0,
        "snapshots": 0,
    }

    session.execute(
        text(
            """
            UPDATE dsh.deletion_requests SET status = 'EXECUTING', started_at = now()
            WHERE request_id = :id
            """
        ),
        {"id": str(request_id)},
    )

    items = session.execute(
        text(
            """
            SELECT plan_item_id, action FROM dsh.deletion_plan_items
            WHERE request_id = :r AND status = 'PENDING'
            ORDER BY CASE action
                WHEN 'TOMBSTONE_OBJECT' THEN 1
                WHEN 'SCRUB_VERSIONS' THEN 2
                WHEN 'PURGE_SEGMENTS' THEN 3
                WHEN 'PURGE_EMBEDDINGS' THEN 4
                WHEN 'ARCHIVE_SPACE' THEN 5
                WHEN 'PURGE_DERIVED_DATA' THEN 6
                ELSE 7
            END
            """
        ),
        {"r": str(request_id)},
    ).mappings().all()

    for item in items:
        action = item["action"]
        try:
            if action == "ARCHIVE_SPACE":
                session.execute(
                    text(
                        """
                        UPDATE dsh.memory_spaces SET status = 'DELETED'
                        WHERE space_id = :s AND status <> 'DELETED'
                        """
                    ),
                    {"s": str(target_id)},
                )
            elif action == "TOMBSTONE_OBJECT":
                for object_id in object_ids:
                    result = session.execute(
                        text(
                            """
                            UPDATE dsh.memory_objects
                            SET status = 'DELETED', deleted_at = now(), updated_at = now()
                            WHERE object_id = :id AND status <> 'PURGED'
                            """
                        ),
                        {"id": str(object_id)},
                    )
                    counts["objects"] += max(result.rowcount or 0, 0)
            elif action == "SCRUB_VERSIONS":
                for object_id in object_ids:
                    result = session.execute(
                        text(
                            """
                            UPDATE dsh.memory_object_versions
                            SET content = '{}'::jsonb, content_text = '', content_hash = :h
                            WHERE object_id = :id
                            """
                        ),
                        {"id": str(object_id), "h": hashlib.sha256(b"").hexdigest()},
                    )
                    counts["versions"] += max(result.rowcount or 0, 0)
            elif action == "PURGE_SEGMENTS":
                for object_id in object_ids:
                    result = session.execute(
                        text("DELETE FROM dsh.retrieval_segments WHERE object_id = :id"),
                        {"id": str(object_id)},
                    )
                    counts["segments"] += max(result.rowcount or 0, 0)
                    session.execute(
                        text("DELETE FROM dsh.retrieval_documents WHERE object_id = :id"),
                        {"id": str(object_id)},
                    )
            elif action == "PURGE_EMBEDDINGS":
                for object_id in object_ids:
                    result = session.execute(
                        text("DELETE FROM dsh.embedding_records WHERE object_id = :id"),
                        {"id": str(object_id)},
                    )
                    counts["embeddings"] += max(result.rowcount or 0, 0)
            elif action == "PURGE_DERIVED_DATA":
                derived = session.execute(
                    text("SELECT dsh.purge_derived_for_objects(CAST(:ids AS text[]))"),
                    {"ids": [str(object_id) for object_id in object_ids]},
                ).scalar_one()
                if isinstance(derived, str):
                    derived = json.loads(derived)
                derived = derived or {}
                derived_counts = derived.get("counts") or {}
                for key in (
                    "assets",
                    "proposals",
                    "provenance",
                    "idempotency",
                    "relations",
                    "pins",
                    "collection_items",
                    "snapshots",
                ):
                    counts[key] = counts.get(key, 0) + int(derived_counts.get(key, 0) or 0)
                _purge_asset_files(list(derived.get("assets") or []))
            elif action == "RECORD_AUDIT":
                common.audit(session, "deletion.executed", actor, "DELETION", request_id,
                             {"target_kind": target_kind, "target_id": str(target_id), "counts": counts})

            session.execute(
                text(
                    """
                    UPDATE dsh.deletion_plan_items SET status = 'DONE', executed_at = now()
                    WHERE plan_item_id = :id
                    """
                ),
                {"id": str(item["plan_item_id"])},
            )
        except Exception:
            session.execute(
                text("UPDATE dsh.deletion_plan_items SET status = 'FAILED', executed_at = now() WHERE plan_item_id = :id"),
                {"id": str(item["plan_item_id"])},
            )
            raise

    session.execute(
        text("UPDATE dsh.deletion_requests SET status = 'COMPLETED', completed_at = now() WHERE request_id = :id"),
        {"id": str(request_id)},
    )
    common.emit_outbox(session, "deletion.completed", "DELETION", request_id, counts)
    return {"request_id": str(request_id), "status": "COMPLETED", "counts": counts}


def verify(session: Session, actor: uuid.UUID, request_id: uuid.UUID) -> dict[str, Any]:
    request = _load_request(session, request_id, ("COMPLETED", "VERIFIED"))
    # 通过 SECURITY DEFINER 统计函数核对，避免应用角色 RLS 影响擦除验证
    stats = session.execute(
        text(
            """
            SELECT live_objects, segments, embeddings, unscrubbed_versions, space_status,
                   assets, unscoped_proposals, unscoped_provenance, unscoped_idempotency,
                   relations, pins, collection_items, snapshots
            FROM dsh.deletion_scope_stats(:kind, :tid)
            """
        ),
        {"kind": request["target_kind"], "tid": str(request["target_id"])},
    ).mappings().one()

    remaining = {
        "live_objects": int(stats["live_objects"]),
        "segments": int(stats["segments"]),
        "embeddings": int(stats["embeddings"]),
        "unscrubbed_versions": int(stats["unscrubbed_versions"]),
        "assets": int(stats["assets"]),
        "unscoped_proposals": int(stats["unscoped_proposals"]),
        "unscoped_provenance": int(stats["unscoped_provenance"]),
        "unscoped_idempotency": int(stats["unscoped_idempotency"]),
        "relations": int(stats["relations"]),
        "pins": int(stats["pins"]),
        "collection_items": int(stats["collection_items"]),
        "snapshots": int(stats["snapshots"]),
    }
    passed = all(value == 0 for value in remaining.values())
    if request["target_kind"] == "SPACE":
        passed = passed and stats["space_status"] != "ACTIVE"
        remaining["space_status"] = stats["space_status"]
    result = "PASS" if passed else "FAIL"
    session.execute(
        text(
            """
            INSERT INTO dsh.deletion_verifications(request_id, result, evidence)
            VALUES (:r, :result, CAST(:evidence AS jsonb))
            """
        ),
        {"r": str(request_id), "result": result, "evidence": json.dumps(remaining, ensure_ascii=False)},
    )
    if passed:
        session.execute(
            text("UPDATE dsh.deletion_requests SET status = 'VERIFIED' WHERE request_id = :id"),
            {"id": str(request_id)},
        )
    common.audit(session, "deletion.verified", actor, "DELETION", request_id,
                 {"result": result, "evidence": remaining})
    return {"request_id": str(request_id), "result": result, "evidence": remaining}


def get_request(session: Session, request_id: uuid.UUID) -> dict[str, Any]:
    request = session.execute(
        text(
            """
            SELECT request_id, requester_principal_id, target_kind, target_id, reason, status,
                   created_at, started_at, completed_at
            FROM dsh.deletion_requests WHERE request_id = :id
            """
        ),
        {"id": str(request_id)},
    ).mappings().first()
    if not request:
        raise error("NOT_FOUND", "删除请求不存在", "DELETION-NOT-FOUND")
    items = session.execute(
        text(
            """
            SELECT plan_item_id, action, status, executed_at
            FROM dsh.deletion_plan_items WHERE request_id = :r ORDER BY plan_item_id
            """
        ),
        {"r": str(request_id)},
    ).mappings().all()
    verifications = session.execute(
        text(
            """
            SELECT verification_id, result, evidence, created_at
            FROM dsh.deletion_verifications WHERE request_id = :r ORDER BY created_at DESC
            """
        ),
        {"r": str(request_id)},
    ).mappings().all()
    result = dict(request)
    result["plan_items"] = [dict(i) for i in items]
    result["verifications"] = [dict(v) for v in verifications]
    return result
