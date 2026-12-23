"""D13 多模态附件：本地存储上传与下载。"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import settings
from ..errors import error
from ..media_probe import probe
from . import common


def _root() -> Path:
    root = Path(settings.dsh_asset_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def upload_asset(session: Session, actor: uuid.UUID, object_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    if not common.can_write(session, "OBJECT", object_id):
        raise error("NOT_AUTHORIZED", "不能为无权写入的对象上传附件", "CANNOT_ACCESS")
    try:
        raw = base64.b64decode(payload.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise error("VALIDATION_FAILED", "content_base64 不是合法的 Base64", "ASSET-BASE64") from None
    if not raw:
        raise error("VALIDATION_FAILED", "附件内容为空", "ASSET-EMPTY")
    if len(raw) > settings.dsh_max_upload_bytes:
        raise error("VALIDATION_FAILED", "附件超过大小限制", "ASSET-TOO-LARGE")

    digest = hashlib.sha256(raw).hexdigest()
    relative = Path(digest[:2]) / digest
    target = _root() / relative
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)

    filename = Path(payload.filename).name or "attachment"
    detected = probe(raw, payload.mime_type, filename)
    row = session.execute(
        text(
            """
            INSERT INTO dsh.multimodal_assets
                (object_id, bucket, object_key, mime_type, byte_size, sha256, media_kind, filename, metadata)
            VALUES (:o, 'local', :k, :m, :s, :h, :kind, :fn, CAST(:meta AS jsonb))
            RETURNING asset_id, object_id, bucket, object_key, mime_type, byte_size, sha256,
                      media_kind, filename, metadata, created_at
            """
        ),
        {
            "o": str(object_id),
            "k": relative.as_posix(),
            "m": payload.mime_type,
            "s": len(raw),
            "h": digest,
            "kind": detected["media_kind"],
            "fn": filename,
            "meta": json.dumps(detected["metadata"], ensure_ascii=False),
        },
    ).mappings().one()
    common.audit(session, "multimodal.asset_uploaded", actor, "OBJECT", object_id,
                 {"asset_id": str(row["asset_id"]), "byte_size": len(raw), "mime_type": payload.mime_type,
                  "media_kind": detected["media_kind"]})
    result = dict(row)
    result["download_url"] = f"/v1/assets/{row['asset_id']}/download"
    return result


def resolve_asset(session: Session, asset_id: uuid.UUID) -> tuple[Path, dict[str, Any]]:
    row = session.execute(
        text(
            """
            SELECT asset_id, object_id, bucket, object_key, mime_type, byte_size, sha256,
                   media_kind, filename, metadata, created_at
            FROM dsh.multimodal_assets WHERE asset_id = :id
            """
        ),
        {"id": str(asset_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "附件不存在或不可见", "ASSET-NOT-FOUND")
    if row["bucket"] != "local":
        raise error("CONFLICT", "该附件存放在对象存储中，请使用预签名地址下载", "ASSET-REMOTE")
    path = _root() / row["object_key"]
    if not path.exists():
        raise error("NOT_FOUND", "附件文件已丢失", "ASSET-MISSING")
    return path, dict(row)
