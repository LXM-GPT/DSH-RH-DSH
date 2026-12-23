"""D12 记忆转换：内容整理、标签提取、摘要、重复检测。"""

from __future__ import annotations

import re
import uuid
from collections import Counter
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import error
from . import common, objects

_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9_\-]{1,}|[\u4e00-\u9fff]{2,}")
_STOPWORDS = {
    "的", "了", "是", "在", "和", "与", "及", "或", "对", "为", "从", "把", "被", "这", "那",
    "一个", "我们", "你们", "他们", "可以", "需要", "使用", "进行", "以及", "因此", "如果",
    "the", "and", "for", "with", "that", "this", "are", "was", "but", "not",
}


def extract_keywords(text: str, limit: int = 8) -> list[str]:
    """D12.7 标签提取：按词频取关键词，中英混排都支持。"""
    tokens = [token.lower() for token in _TOKEN.findall(text or "")]
    tokens = [token for token in tokens if token not in _STOPWORDS and len(token) >= 2]
    if not tokens:
        return []
    ranked = [token for token, _ in Counter(tokens).most_common(limit * 2)]
    # 中文长词优先保留，避免被同前缀短词淹没
    chosen: list[str] = []
    for token in ranked:
        if any(token in other and token != other for other in chosen):
            continue
        chosen.append(token)
        if len(chosen) >= limit:
            break
    return chosen


def summarize(text: str, max_len: int = 140) -> str:
    """D12.13 摘要生成：按句子截断，不做模型调用。"""
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if not cleaned:
        return ""
    pieces = re.split(r"(?<=[。！？.!?])\s*", cleaned)
    summary = ""
    for piece in pieces:
        if len(summary) + len(piece) > max_len:
            break
        summary += piece
    return (summary or cleaned[:max_len]).strip()


def enrich(session: Session, actor: uuid.UUID, object_id: uuid.UUID) -> dict[str, Any]:
    """对对象执行一次内容整理：提取标签、生成摘要并登记转换记录。"""
    obj = objects.get_object(session, object_id)
    if not common.can_write(session, "OBJECT", object_id):
        raise error("NOT_AUTHORIZED", "不能整理无权写入的对象", "CANNOT_ACCESS")

    text_value = obj["content_text"] or ""
    if not text_value.strip():
        raise error("VALIDATION_FAILED", "对象没有可整理的文本内容", "ENRICH-EMPTY")

    keywords = extract_keywords(text_value)
    summary = summarize(text_value)
    existing = list(obj.get("tags") or [])
    merged = existing + [tag for tag in keywords if tag not in existing]
    merged = merged[:16]

    session.execute(
        text("UPDATE dsh.memory_objects SET tags = :tags, updated_at = now() WHERE object_id = :o"),
        {"tags": merged, "o": str(object_id)},
    )

    runs = []
    for run_type, output_ref in (
        ("TAG", "tags:" + ",".join(keywords)),
        ("SUMMARIZE", "summary:" + summary[:60]),
    ):
        runs.append(
            dict(
                session.execute(
                    text(
                        """
                        INSERT INTO dsh.transformation_runs
                            (object_id, version_no, run_type, provider, status, input_digest, output_ref, requested_by)
                        VALUES (:o, :v, :t, 'internal-rules', 'SUCCEEDED', :d, :ref, :by)
                        RETURNING run_id, run_type, status, output_ref
                        """
                    ),
                    {
                        "o": str(object_id),
                        "v": obj["current_version_no"],
                        "t": run_type,
                        "d": obj["content_hash"],
                        "ref": output_ref,
                        "by": str(actor),
                    },
                ).mappings().one()
            )
        )

    common.audit(session, "memory_object.enriched", actor, "OBJECT", object_id,
                 {"added_tags": [tag for tag in keywords if tag not in existing], "summary": summary[:120]})
    return {
        "object_id": str(object_id),
        "added_tags": [tag for tag in keywords if tag not in existing],
        "tags": merged,
        "summary": summary,
        "runs": runs,
    }


def duplicates(session: Session, object_id: uuid.UUID) -> dict[str, Any]:
    """D12.9 重复内容识别：同 space 内内容哈希相同的其他对象。"""
    obj = objects.get_object(session, object_id)
    rows = session.execute(
        text(
            """
            SELECT o.object_id, o.title, o.status, o.current_version_no, o.updated_at
            FROM dsh.memory_objects o
            JOIN dsh.memory_object_versions v
              ON v.object_id = o.object_id AND v.version_no = o.current_version_no
            WHERE o.object_id <> :id
              AND o.space_id = :s
              AND v.content_hash = :h
            ORDER BY o.updated_at DESC
            """
        ),
        {"id": str(object_id), "s": str(obj["space_id"]), "h": obj["content_hash"]},
    ).mappings().all()
    return {"object_id": str(object_id), "content_hash": obj["content_hash"], "items": [dict(r) for r in rows]}
