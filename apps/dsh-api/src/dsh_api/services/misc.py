"""D12 转换、D13 多模态、D14 Agent 绑定、D16 维护评估。"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import settings
from ..errors import error
from ..media_probe import classify
from . import common, objects


def create_transformation_run(session: Session, actor: uuid.UUID, payload: Any) -> dict[str, Any]:
    obj = objects.get_object(session, payload.object_id)
    if not common.can_write(session, "OBJECT", payload.object_id):
        raise error("NOT_AUTHORIZED", "不能转换无权写入的对象", "CANNOT_ACCESS")
    version_no = payload.version_no or obj["current_version_no"]
    digest = obj["content_hash"] or ""
    status = "SUCCEEDED" if payload.output_ref else "PENDING"
    row = session.execute(
        text(
            """
            INSERT INTO dsh.transformation_runs
                (object_id, version_no, run_type, provider, status, input_digest, output_ref, requested_by)
            VALUES (:o, :v, :t, :p, :s, :d, :ref, :by)
            RETURNING run_id, object_id, version_no, run_type, provider, status, output_ref, created_at
            """
        ),
        {
            "o": str(payload.object_id),
            "v": version_no,
            "t": payload.run_type,
            "p": payload.provider,
            "s": status,
            "d": digest,
            "ref": payload.output_ref,
            "by": str(actor),
        },
    ).mappings().one()
    common.audit(session, "transformation.recorded", actor, "OBJECT", payload.object_id,
                 {"run_id": str(row["run_id"]), "run_type": payload.run_type, "status": status})
    common.emit_outbox(session, "transformation.run.recorded", "OBJECT", payload.object_id,
                       {"run_id": str(row["run_id"]), "run_type": payload.run_type})
    return dict(row)


def list_transformation_runs(session: Session, object_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT run_id, object_id, version_no, run_type, provider, status, output_ref, created_at, finished_at
            FROM dsh.transformation_runs WHERE object_id = :id ORDER BY created_at DESC
            """
        ),
        {"id": str(object_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def presign_upload(session: Session, actor: uuid.UUID, payload: Any) -> dict[str, Any]:
    if not common.can_write(session, "OBJECT", payload.object_id):
        raise error("NOT_AUTHORIZED", "不能为无权写入的对象上传附件", "CANNOT_ACCESS")
    try:
        import boto3
        from botocore.config import Config

        client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            config=Config(s3={"addressing_style": "path" if settings.s3_use_path_style else "auto"}),
        )
        object_key = f"{payload.object_id}/{uuid.uuid4()}-{payload.filename}"
        url = client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": settings.s3_bucket_dsh_multimodal,
                "Key": object_key,
                "ContentType": payload.mime_type,
            },
            ExpiresIn=payload.expires_seconds,
        )
        return {
            "upload_url": url,
            "bucket": settings.s3_bucket_dsh_multimodal,
            "object_key": object_key,
            "expires_seconds": payload.expires_seconds,
        }
    except Exception as exc:  # 对象存储不可用时给出明确错误
        raise error("SERVICE_UNAVAILABLE", f"对象存储不可用：{exc}", "S3-UNAVAILABLE") from None


def register_asset(session: Session, actor: uuid.UUID, payload: Any) -> dict[str, Any]:
    if not common.can_write(session, "OBJECT", payload.object_id):
        raise error("NOT_AUTHORIZED", "不能为无权写入的对象登记附件", "CANNOT_ACCESS")
    row = session.execute(
        text(
            """
            INSERT INTO dsh.multimodal_assets
                (object_id, bucket, object_key, mime_type, byte_size, sha256, media_kind, metadata)
            VALUES (:o, :b, :k, :m, :s, :h, :kind, '{}'::jsonb)
            RETURNING asset_id, object_id, bucket, object_key, mime_type, byte_size, sha256,
                      media_kind, filename, metadata, created_at
            """
        ),
        {
            "o": str(payload.object_id),
            "b": payload.bucket or settings.s3_bucket_dsh_multimodal,
            "k": payload.object_key,
            "m": payload.mime_type,
            "s": payload.byte_size,
            "h": payload.sha256,
            "kind": classify(payload.mime_type, payload.object_key),
        },
    ).mappings().one()
    common.audit(session, "multimodal.asset_registered", actor, "OBJECT", payload.object_id,
                 {"asset_id": str(row["asset_id"]), "mime_type": payload.mime_type})
    return dict(row)


def list_assets(session: Session, object_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT asset_id, object_id, bucket, object_key, mime_type, byte_size, sha256,
                   media_kind, filename, metadata, created_at
            FROM dsh.multimodal_assets WHERE object_id = :id ORDER BY created_at DESC
            """
        ),
        {"id": str(object_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def set_agent_binding(session: Session, actor: uuid.UUID, actor_type: str, agent_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    if actor != agent_id and actor_type != "HUMAN":
        raise error("NOT_AUTHORIZED", "只有 Agent 自身或人类管理者可以变更绑定", "CANNOT_ACCESS")
    target_type = session.execute(
        text("SELECT principal_type FROM dsh.principals WHERE principal_id = :p"),
        {"p": str(agent_id)},
    ).scalar_one_or_none()
    if target_type not in ("AGENT", "PERSONA"):
        raise error("VALIDATION_FAILED", "目标主体不是 Agent/Persona", "BINDING-TARGET")
    row = session.execute(
        text(
            """
            INSERT INTO dsh.agent_bindings
                (agent_principal_id, runtime_kind, runtime_ref, model_provider, model_name, updated_at)
            VALUES (:a, :rk, :rr, :mp, :mn, now())
            ON CONFLICT (agent_principal_id) DO UPDATE
            SET runtime_kind = EXCLUDED.runtime_kind,
                runtime_ref = EXCLUDED.runtime_ref,
                model_provider = EXCLUDED.model_provider,
                model_name = EXCLUDED.model_name,
                updated_at = now()
            RETURNING agent_principal_id, runtime_kind, runtime_ref, model_provider, model_name, updated_at
            """
        ),
        {
            "a": str(agent_id),
            "rk": payload.runtime_kind,
            "rr": payload.runtime_ref,
            "mp": payload.model_provider,
            "mn": payload.model_name,
        },
    ).mappings().one()
    common.audit(session, "agent.binding_updated", actor, "PRINCIPAL", agent_id,
                 {"runtime_kind": payload.runtime_kind, "model_provider": payload.model_provider,
                  "model_name": payload.model_name})
    return dict(row)


def get_agent_binding(session: Session, agent_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT agent_principal_id, runtime_kind, runtime_ref, model_provider, model_name, updated_at
            FROM dsh.agent_bindings WHERE agent_principal_id = :a
            """
        ),
        {"a": str(agent_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "Agent 绑定不存在", "BINDING-NOT-FOUND")
    return dict(row)


def maintenance_report(session: Session) -> dict[str, Any]:
    counts = session.execute(
        text(
            """
            SELECT
              (SELECT count(*) FROM dsh.memory_objects WHERE status = 'ACTIVE') AS active_objects,
              (SELECT count(*) FROM dsh.memory_objects WHERE status IN ('DELETED','PURGED')) AS deleted_objects,
              (SELECT count(*) FROM dsh.memory_spaces WHERE status = 'ACTIVE') AS active_spaces,
              (SELECT count(*) FROM dsh.retrieval_documents) AS documents,
              (SELECT count(*) FROM dsh.retrieval_segments) AS segments,
              (SELECT count(*) FROM dsh.embedding_records) AS embeddings,
              (SELECT count(*) FROM dsh.transformation_runs WHERE status = 'PENDING') AS pending_runs,
              (SELECT count(*) FROM dsh.outbox_events WHERE status = 'PENDING') AS pending_outbox
            """
        )
    ).mappings().one()

    orphans = session.execute(
        text(
            """
            SELECT count(*) FROM dsh.memory_objects o
            WHERE o.status = 'ACTIVE'
              AND NOT EXISTS (SELECT 1 FROM dsh.retrieval_documents d WHERE d.object_id = o.object_id)
            """
        )
    ).scalar_one()

    unscoped = session.execute(
        text(
            """
            SELECT count(*) FROM dsh.memory_objects o
            WHERE o.current_version_no > 0
              AND NOT EXISTS (
                  SELECT 1 FROM dsh.provenance_records p
                  WHERE p.object_id = o.object_id AND p.version_no = o.current_version_no
              )
            """
        )
    ).scalar_one()

    duplicates = session.execute(
        text(
            """
            SELECT count(*) FROM (
                SELECT content_hash FROM dsh.memory_object_versions
                GROUP BY content_hash HAVING count(*) > 1
            ) t
            """
        )
    ).scalar_one()

    audit = audit_integrity(session)
    return {
        "counts": dict(counts),
        "gaps": {
            "objects_without_projection": int(orphans),
            "versions_without_provenance": int(unscoped),
            "duplicate_content_groups": int(duplicates),
        },
        "audit": audit,
        "recommendations": _recommendations(int(orphans), int(unscoped), int(duplicates)),
    }


def _recommendations(orphans: int, unscoped: int, duplicates: int) -> list[str]:
    tips: list[str] = []
    if orphans:
        tips.append(f"有 {orphans} 个活动对象缺少检索投影，建议执行空间重建")
    if unscoped:
        tips.append(f"有 {unscoped} 个版本缺少溯源记录，建议补充来源")
    if duplicates:
        tips.append(f"检测到 {duplicates} 组重复内容，建议合并或标注替代关系")
    if not tips:
        tips.append("记忆库状态健康")
    return tips


def evaluation_metrics(session: Session) -> dict[str, Any]:
    """D16 评估指标：检索质量、覆盖度与综合健康分。"""
    coverage = session.execute(
        text(
            """
            SELECT
              (SELECT count(*) FROM dsh.memory_objects WHERE status = 'ACTIVE') AS active_objects,
              (SELECT count(DISTINCT o.object_id) FROM dsh.memory_objects o
               WHERE o.status = 'ACTIVE'
                 AND EXISTS (SELECT 1 FROM dsh.retrieval_documents d WHERE d.object_id = o.object_id)) AS projected,
              (SELECT count(DISTINCT o.object_id) FROM dsh.memory_objects o
               WHERE o.status = 'ACTIVE'
                 AND EXISTS (SELECT 1 FROM dsh.provenance_records p
                             WHERE p.object_id = o.object_id AND p.version_no = o.current_version_no)) AS scoped,
              (SELECT count(*) FROM (
                   SELECT content_hash FROM dsh.memory_object_versions
                   GROUP BY content_hash HAVING count(*) > 1) t) AS duplicate_groups,
              (SELECT count(*) FROM dsh.memory_objects WHERE status IN ('DELETED','PURGED')) AS deleted_objects,
              (SELECT count(*) FROM dsh.memory_objects
               WHERE status = 'ACTIVE' AND expires_at IS NOT NULL
                 AND expires_at <= now() + interval '7 days') AS expiring_in_7_days,
              (SELECT count(*) FROM dsh.outbox_events WHERE status = 'PENDING') AS pending_outbox
            """
        )
    ).mappings().one()

    search_rows = session.execute(
        text(
            """
            SELECT payload FROM dsh.audit_events
            WHERE event_type = 'retrieval.searched'
            ORDER BY occurred_at DESC
            LIMIT 500
            """
        )
    ).scalars().all()
    hits: list[int] = []
    latencies: list[int] = []
    for payload in search_rows:
        if isinstance(payload, str):
            payload = json.loads(payload)
        hits.append(int(payload.get("hits", 0) or 0))
        latencies.append(int(payload.get("took_ms", 0) or 0))

    queries = len(hits)
    zero = sum(1 for value in hits if value == 0)
    retrieval = {
        "queries": queries,
        "avg_hits": round(sum(hits) / queries, 2) if queries else 0.0,
        "avg_latency_ms": round(sum(latencies) / queries, 1) if queries else 0.0,
        "hit_rate": round((queries - zero) / queries, 4) if queries else 1.0,
        "zero_result_rate": round(zero / queries, 4) if queries else 0.0,
    }

    active = int(coverage["active_objects"])
    projected = int(coverage["projected"])
    scoped = int(coverage["scoped"])
    duplicates = int(coverage["duplicate_groups"])
    projection_ratio = projected / active if active else 1.0
    provenance_ratio = scoped / active if active else 1.0
    audit = audit_integrity(session)

    score = (
        35 * projection_ratio
        + 25 * provenance_ratio
        + 15 * (1.0 if audit["intact"] else 0.0)
        + 15 * (1.0 - retrieval["zero_result_rate"])
        + 10 * (1.0 - min(1.0, duplicates / active * 10 if active else 0.0))
    )
    score = int(max(0, min(100, round(score))))
    grade = "A" if score >= 90 else "B" if score >= 75 else "C" if score >= 60 else "D"

    suggestions = _recommendations(active - projected, active - scoped, duplicates)
    if retrieval["zero_result_rate"] > 0.3:
        suggestions.append("零结果检索占比偏高，建议检查投影覆盖率或查询表达方式")
    if retrieval["avg_latency_ms"] > 800:
        suggestions.append("检索平均耗时偏高，建议压缩分段或更新向量索引")

    return {
        "health_score": score,
        "grade": grade,
        "retrieval": retrieval,
        "coverage": {
            "active_objects": active,
            "projected_objects": projected,
            "projection_ratio": round(projection_ratio, 4),
            "provenance_objects": scoped,
            "provenance_ratio": round(provenance_ratio, 4),
            "duplicate_groups": duplicates,
        },
        "lifecycle": {
            "expiring_in_7_days": int(coverage["expiring_in_7_days"]),
            "deleted_objects": int(coverage["deleted_objects"]),
            "pending_outbox": int(coverage["pending_outbox"]),
        },
        "audit": {"events": audit["events"], "intact": audit["intact"]},
        "suggestions": suggestions,
    }


def audit_integrity(session: Session) -> dict[str, Any]:
    rows = session.execute(
        text(
            """
            SELECT event_id, event_type, subject_kind, subject_id, payload, prev_hash, entry_hash
            FROM dsh.audit_events
            ORDER BY chain_seq
            """
        )
    ).mappings().all()
    import hashlib

    prev = None
    broken = 0
    for row in rows:
        canonical = json.dumps(row["payload"], sort_keys=True, ensure_ascii=False, default=str)
        material = f"{prev or ''}|{row['event_type']}|{row['subject_kind']}|{row['subject_id']}|{canonical}"
        expected = hashlib.sha256(material.encode("utf-8")).hexdigest()
        if row["prev_hash"] != prev or row["entry_hash"] != expected:
            broken += 1
        prev = row["entry_hash"]
    return {"events": len(rows), "broken": broken, "head": prev, "intact": broken == 0}
