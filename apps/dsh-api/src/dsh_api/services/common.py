"""跨域公共能力：内容规范化、审计哈希链、幂等、Outbox。"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import error

_WS = re.compile(r"[ \t\u3000]+")
_BLANK_LINES = re.compile(r"\n{3,}")


def normalize_text(text: str) -> str:
    """D12.4 内容规范化：折叠多余空白，压缩连续空行。"""
    collapsed = _WS.sub(" ", text)
    collapsed = _BLANK_LINES.sub("\n\n", collapsed)
    return collapsed.strip()


def normalize_content(content: Any) -> tuple[Any, str]:
    """把任意记忆内容规范化为 (jsonb 值, 可检索文本)。"""
    if isinstance(content, str):
        text = normalize_text(content)
        return {"text": text}, text
    if isinstance(content, list):
        return {"items": content}, json.dumps(content, ensure_ascii=False, default=str)
    if isinstance(content, dict):
        candidate = content.get("text")
        if isinstance(candidate, str) and candidate.strip():
            return content, normalize_text(candidate)
        return content, json.dumps(content, ensure_ascii=False, default=str)
    raise error("VALIDATION_FAILED", "content 必须是对象、数组或字符串", "CONTENT-SHAPE")


def content_hash(content: Any) -> str:
    canonical = json.dumps(content, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def payload_digest(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def rowdict(row: Any) -> dict[str, Any]:
    return dict(row)


def audit(
    session: Session,
    event_type: str,
    actor_principal_id: uuid.UUID | None,
    subject_kind: str,
    subject_id: uuid.UUID | None,
    payload: dict[str, Any] | None = None,
) -> uuid.UUID:
    """追加审计事件并维护全局哈希链（串行化写入保证链完整）。"""
    session.execute(text("SELECT pg_advisory_xact_lock(hashtext('dsh.audit.chain'))"))
    # 全局链需要读取任意主体的最后一条，走 SECURITY DEFINER 函数绕过审计查询隔离
    prev = session.execute(text("SELECT dsh.last_audit_hash()")).scalar_one_or_none()
    body = payload or {}
    canonical = json.dumps(body, sort_keys=True, ensure_ascii=False, default=str)
    material = f"{prev or ''}|{event_type}|{subject_kind}|{subject_id}|{canonical}"
    entry_hash = hashlib.sha256(material.encode("utf-8")).hexdigest()
    # 不使用 RETURNING：审计查询受 RLS 约束，登录/注册等无主体上下文时
    # INSERT ... RETURNING 会因 SELECT 策略拒绝返回新行。
    event_id = uuid.uuid4()
    session.execute(
        text(
            """
            INSERT INTO dsh.audit_events
                (event_id, event_type, actor_principal_id, subject_kind, subject_id,
                 payload, prev_hash, entry_hash)
            VALUES (:event_id, :event_type, :actor, :subject_kind, :subject_id,
                    CAST(:payload AS jsonb), :prev_hash, :entry_hash)
            """
        ),
        {
            "event_id": str(event_id),
            "event_type": event_type,
            "actor": str(actor_principal_id) if actor_principal_id else None,
            "subject_kind": subject_kind,
            "subject_id": str(subject_id) if subject_id else None,
            "payload": canonical,
            "prev_hash": prev,
            "entry_hash": entry_hash,
        },
    )
    return event_id


def emit_outbox(
    session: Session,
    event_type: str,
    aggregate_kind: str,
    aggregate_id: uuid.UUID,
    payload: dict[str, Any] | None = None,
) -> None:
    session.execute(
        text(
            """
            INSERT INTO dsh.outbox_events
                (event_type, aggregate_kind, aggregate_id, payload, owner_principal_id)
            VALUES (:event_type, :aggregate_kind, :aggregate_id, CAST(:payload AS jsonb),
                    dsh.current_principal())
            """
        ),
        {
            "event_type": event_type,
            "aggregate_kind": aggregate_kind,
            "aggregate_id": str(aggregate_id),
            "payload": json.dumps(payload or {}, ensure_ascii=False, default=str),
        },
    )


def begin_idempotent(
    session: Session,
    principal_id: uuid.UUID,
    key: str | None,
    fingerprint: str,
) -> dict[str, Any] | None:
    """返回已存在的响应表示命中幂等重放；返回 None 表示首次执行。"""
    if not key:
        return None
    row = session.execute(
        text(
            """
            SELECT request_fingerprint, response
            FROM dsh.idempotency_records
            WHERE principal_id = :p AND idempotency_key = :k
            """
        ),
        {"p": str(principal_id), "k": key},
    ).mappings().first()
    if row:
        if row["request_fingerprint"] != fingerprint:
            raise error("CONFLICT", "幂等键已用于不同请求", "IDEMPOTENCY-CONFLICT")
        return row["response"]
    session.execute(
        text(
            """
            INSERT INTO dsh.idempotency_records(principal_id, idempotency_key, request_fingerprint)
            VALUES (:p, :k, :f)
            ON CONFLICT DO NOTHING
            """
        ),
        {"p": str(principal_id), "k": key, "f": fingerprint},
    )
    return None


def finish_idempotent(
    session: Session,
    principal_id: uuid.UUID,
    key: str | None,
    response: dict[str, Any],
) -> None:
    if not key:
        return
    session.execute(
        text(
            """
            UPDATE dsh.idempotency_records
            SET response = CAST(:r AS jsonb)
            WHERE principal_id = :p AND idempotency_key = :k
            """
        ),
        {"p": str(principal_id), "k": key, "r": json.dumps(response, ensure_ascii=False, default=str)},
    )


def can_read(session: Session, kind: str, resource_id: uuid.UUID) -> bool:
    fn = "dsh.can_read_object" if kind == "OBJECT" else "dsh.can_read_space"
    return bool(session.execute(text(f"SELECT {fn}(:id)"), {"id": str(resource_id)}).scalar())


def can_write(session: Session, kind: str, resource_id: uuid.UUID) -> bool:
    fn = "dsh.can_write_object" if kind == "OBJECT" else "dsh.can_write_space"
    return bool(session.execute(text(f"SELECT {fn}(:id)"), {"id": str(resource_id)}).scalar())


def can_admin(session: Session, kind: str, resource_id: uuid.UUID) -> bool:
    fn = "dsh.can_admin_object" if kind == "OBJECT" else "dsh.can_admin_space"
    return bool(session.execute(text(f"SELECT {fn}(:id)"), {"id": str(resource_id)}).scalar())


def can_manage_principal(session: Session, target_id: uuid.UUID) -> bool:
    """当前主体是否可管理目标主体：本人或自己名下的 Agent/Persona。"""
    return bool(
        session.execute(
            text("SELECT dsh.can_manage_principal(:t)"), {"t": str(target_id)}
        ).scalar()
    )


def is_principal_visible(session: Session, target_id: uuid.UUID) -> bool:
    """当前主体是否可见目标主体：自己、名下 Agent，或 Agent 的归属人类。"""
    return bool(
        session.execute(
            text("SELECT dsh.is_principal_visible(:t)"), {"t": str(target_id)}
        ).scalar()
    )
