"""D9 版本演化：差异、回滚与快照。"""

from __future__ import annotations

import difflib
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import error
from ..schemas import ObjectUpdate
from . import common, objects


def diff_versions(session: Session, object_id: uuid.UUID, from_version: int, to_version: int) -> dict[str, Any]:
    if from_version == to_version:
        raise error("VALIDATION_FAILED", "对比的两个版本相同", "DIFF-SAME-VERSION")
    left = objects.get_version(session, object_id, from_version)
    right = objects.get_version(session, object_id, to_version)
    left_lines = (left["content_text"] or "").splitlines()
    right_lines = (right["content_text"] or "").splitlines()
    diff_text = "\n".join(
        difflib.unified_diff(
            left_lines,
            right_lines,
            fromfile=f"v{from_version}",
            tofile=f"v{to_version}",
            lineterm="",
        )
    )
    added = sum(1 for line in diff_text.splitlines() if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in diff_text.splitlines() if line.startswith("-") and not line.startswith("---"))
    return {
        "object_id": object_id,
        "from_version": from_version,
        "to_version": to_version,
        "changed": left["content_hash"] != right["content_hash"],
        "added_lines": added,
        "removed_lines": removed,
        "from_hash": left["content_hash"],
        "to_hash": right["content_hash"],
        "diff": diff_text[:20000],
    }


def rollback(
    session: Session,
    actor: uuid.UUID,
    actor_type: str,
    object_id: uuid.UUID,
    version_no: int,
    change_summary: str | None,
) -> dict[str, Any]:
    """回滚不删除历史，而是把旧版本内容作为新版本追加。"""
    target = objects.get_version(session, object_id, version_no)
    payload = ObjectUpdate(
        content=target["content"],
        change_summary=change_summary or f"回滚到 v{version_no}",
    )
    updated = objects.append_version(session, actor, actor_type, object_id, payload, None)
    new_version = updated["current_version_no"]

    session.execute(
        text(
            """
            INSERT INTO dsh.provenance_records
                (object_id, version_no, source_type, source_ref, recorded_by)
            VALUES (:o, :v, 'DERIVATION', :ref, :b)
            """
        ),
        {"o": str(object_id), "v": new_version, "ref": f"object:{object_id}:v{version_no}", "b": str(actor)},
    )
    session.execute(
        text(
            """
            INSERT INTO dsh.memory_object_states(object_id, version_no, state_kind, source_ref)
            VALUES (:o, :v, 'DERIVED', :ref)
            """
        ),
        {"o": str(object_id), "v": new_version, "ref": f"rollback:v{version_no}"},
    )
    common.audit(session, "memory_object.rolled_back", actor, "OBJECT", object_id,
                 {"from_version": version_no, "new_version": new_version})
    return objects.get_object(session, object_id)


def create_snapshot(
    session: Session,
    actor: uuid.UUID,
    object_id: uuid.UUID,
    label: str | None,
) -> dict[str, Any]:
    obj = objects.get_object(session, object_id)
    if not common.can_write(session, "OBJECT", object_id):
        raise error("NOT_AUTHORIZED", "不能为无权写入的对象创建快照", "CANNOT_ACCESS")
    row = session.execute(
        text(
            """
            INSERT INTO dsh.object_snapshots(object_id, version_no, label, created_by)
            VALUES (:o, :v, :l, :b)
            RETURNING snapshot_id, object_id, version_no, label, created_by, created_at
            """
        ),
        {"o": str(object_id), "v": obj["current_version_no"], "l": label, "b": str(actor)},
    ).mappings().one()
    common.audit(session, "memory_object.snapshot_created", actor, "OBJECT", object_id,
                 {"snapshot_id": str(row["snapshot_id"]), "version_no": row["version_no"], "label": label})
    return dict(row)


def list_snapshots(session: Session, object_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT snapshot_id, object_id, version_no, label, created_by, created_at
            FROM dsh.object_snapshots WHERE object_id = :o ORDER BY created_at DESC
            """
        ),
        {"o": str(object_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def restore_snapshot(
    session: Session,
    actor: uuid.UUID,
    actor_type: str,
    snapshot_id: uuid.UUID,
) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT snapshot_id, object_id, version_no, label
            FROM dsh.object_snapshots WHERE snapshot_id = :s
            """
        ),
        {"s": str(snapshot_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "快照不存在或不可见", "SNAPSHOT-NOT-FOUND")
    result = rollback(
        session, actor, actor_type, row["object_id"], row["version_no"],
        f"从快照 {row['label'] or str(row['snapshot_id'])[:8]} 恢复",
    )
    common.audit(session, "memory_object.snapshot_restored", actor, "OBJECT", row["object_id"],
                 {"snapshot_id": str(snapshot_id), "version_no": row["version_no"]})
    return result
