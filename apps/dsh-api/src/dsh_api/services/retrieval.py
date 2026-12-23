"""D6 记忆检索：投影、分段、向量与混合检索。"""

from __future__ import annotations

import logging
import re
import time
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import embedding
from ..errors import AppError, error
from . import common, objects

CHUNK_SIZE = 600
logger = logging.getLogger(__name__)


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{v:.8f}" for v in vector) + "]"


def _chunks(content: str) -> list[str]:
    text_content = content.strip()
    if not text_content:
        return []
    paragraphs = [p.strip() for p in text_content.split("\n") if p.strip()]
    chunks: list[str] = []
    buffer = ""
    for paragraph in paragraphs:
        if len(buffer) + len(paragraph) + 1 <= CHUNK_SIZE:
            buffer = f"{buffer}\n{paragraph}".strip()
            continue
        if buffer:
            chunks.append(buffer)
        while len(paragraph) > CHUNK_SIZE:
            chunks.append(paragraph[:CHUNK_SIZE])
            paragraph = paragraph[CHUNK_SIZE:]
        buffer = paragraph
    if buffer:
        chunks.append(buffer)
    return chunks


def _insert_embeddings(
    session: Session,
    object_id: uuid.UUID,
    segment_ids: list[uuid.UUID],
    segments: list[str],
    timeout_seconds: float | None,
) -> str:
    vectors, model = embedding.embed_many(segments, timeout_seconds=timeout_seconds)
    for segment_id, vector in zip(segment_ids, vectors, strict=True):
        session.execute(
            text(
                """
                INSERT INTO dsh.embedding_records(segment_id, object_id, model, dimension, vector)
                VALUES (:s, :o, :m, :d, CAST(:v AS vector))
                ON CONFLICT (segment_id, model) DO UPDATE SET vector = EXCLUDED.vector
                """
            ),
            {
                "s": str(segment_id),
                "o": str(object_id),
                "m": model,
                "d": len(vector),
                "v": _vector_literal(vector),
            },
        )
    return model


def project_object(
    session: Session,
    actor: uuid.UUID,
    object_id: uuid.UUID,
    version_no: int | None,
    *,
    allow_embedding_failure: bool = False,
    embedding_timeout: float | None = None,
    embed: bool = True,
) -> dict[str, Any]:
    """重建对象投影。

    文本分段总是生成（关键词检索立即可用）；向量化是可选步骤。
    写入路径传 allow_embedding_failure=True，vLLM 不可用不会影响记忆保存；
    显式投影/重建保持严格模式（向量失败则报错）。
    """
    obj = objects.get_object(session, object_id)
    if not common.can_write(session, "OBJECT", object_id):
        raise error("NOT_AUTHORIZED", "不能为无权写入的对象建立检索投影", "CANNOT_ACCESS")
    target_version = version_no or obj["current_version_no"]
    version = objects.get_version(session, object_id, target_version)
    content_text = version["content_text"] or ""
    if not content_text.strip():
        raise error("VALIDATION_FAILED", "内容为空，无法建立投影", "EMPTY-CONTENT")

    provider_name = embedding.get_provider().name
    # 同一对象只保留当前版本的投影，避免旧版本内容污染检索
    session.execute(
        text("DELETE FROM dsh.retrieval_documents WHERE object_id = :o"),
        {"o": str(object_id)},
    )
    document_id = session.execute(
        text(
            """
            INSERT INTO dsh.retrieval_documents
                (object_id, version_no, space_id, owner_principal_id, content_text, embedding_model)
            VALUES (:o, :v, :s, :p, :c, :m)
            RETURNING document_id
            """
        ),
        {
            "o": str(object_id),
            "v": target_version,
            "s": str(obj["space_id"]),
            "p": str(actor),
            "c": content_text,
            "m": provider_name,
        },
    ).scalar_one()

    segments = _chunks(content_text)
    segment_ids: list[uuid.UUID] = []
    for index, chunk in enumerate(segments, start=1):
        segment_ids.append(
            session.execute(
                text(
                    """
                    INSERT INTO dsh.retrieval_segments(document_id, object_id, segment_no, content_text, token_count)
                    VALUES (:d, :o, :n, :c, :t)
                    RETURNING segment_id
                    """
                ),
                {
                    "d": str(document_id),
                    "o": str(object_id),
                    "n": index,
                    "c": chunk,
                    "t": max(1, len(chunk) // 2),
                },
            ).scalar_one()
        )

    embedded = False
    model_name = provider_name
    if embed and segments:
        try:
            if allow_embedding_failure:
                with session.begin_nested():
                    model_name = _insert_embeddings(
                        session, object_id, segment_ids, segments, embedding_timeout
                    )
                embedded = True
            else:
                model_name = _insert_embeddings(
                    session, object_id, segment_ids, segments, embedding_timeout
                )
                embedded = True
        except Exception as exc:  # noqa: BLE001 - 向量失败不应阻断权威内容与关键词投影
            if not allow_embedding_failure:
                raise
            logger.warning(
                "投影向量化失败，保留关键词分段 object=%s error=%s", object_id, type(exc).__name__
            )

    common.audit(
        session,
        "retrieval.projection_built",
        actor,
        "OBJECT",
        object_id,
        {
            "version_no": target_version,
            "segments": len(segments),
            "embedded": embedded,
            "embedding_model": model_name if embedded else None,
        },
    )
    common.emit_outbox(
        session,
        "retrieval.document.projected",
        "OBJECT",
        object_id,
        {"version_no": target_version, "segments": len(segments), "embedded": embedded},
    )
    return {
        "document_id": document_id,
        "object_id": object_id,
        "version_no": target_version,
        "segments": len(segments),
        "embedded": embedded,
        "embedding_model": model_name if embedded else None,
    }


_FILTER_SQL = """
    o.status = 'ACTIVE'
    AND (CAST(:space AS text) IS NULL OR o.space_id = CAST(:space AS uuid))
    AND (CAST(:type AS text) IS NULL OR o.object_type = CAST(:type AS text))
    AND (CAST(:tag AS text) IS NULL OR CAST(:tag AS text) = ANY (o.tags))
    AND (CAST(:source AS text) IS NULL OR EXISTS (
            SELECT 1 FROM dsh.provenance_records p
            WHERE p.object_id = o.object_id
              AND p.source_type = CAST(:source AS text)
        ))
    AND (CAST(:after AS timestamptz) IS NULL OR o.created_at >= CAST(:after AS timestamptz))
    AND (CAST(:before AS timestamptz) IS NULL OR o.created_at <= CAST(:before AS timestamptz))
"""


def _filter_params(payload: Any) -> dict[str, Any]:
    return {
        "space": str(payload.space_id) if payload.space_id else None,
        "type": payload.object_type,
        "tag": payload.tag,
        "source": payload.source_type,
        "after": payload.created_after,
        "before": payload.created_before,
    }


def _vector_hits(
    session: Session, query_vector: list[float], limit: int, payload: Any, model: str
) -> dict[uuid.UUID, dict[str, Any]]:
    rows = session.execute(
        text(
            f"""
            SELECT e.segment_id, s.object_id, s.content_text,
                   1 - (e.vector <=> CAST(:v AS vector)) AS score
            FROM dsh.embedding_records e
            JOIN dsh.retrieval_segments s ON s.segment_id = e.segment_id
            JOIN dsh.memory_objects o ON o.object_id = s.object_id
            JOIN dsh.retrieval_documents d
              ON d.document_id = s.document_id
             AND d.version_no = o.current_version_no
            WHERE {_FILTER_SQL}
              AND e.model = :model
            ORDER BY e.vector <=> CAST(:v AS vector)
            LIMIT :n
            """
        ),
        {
            **_filter_params(payload),
            "v": _vector_literal(query_vector),
            "n": limit,
            "model": model,
        },
    ).mappings().all()
    return {
        row["segment_id"]: {
            "segment_id": row["segment_id"],
            "object_id": row["object_id"],
            "content_text": row["content_text"],
            "vector_score": float(row["score"]),
            "keyword_score": 0.0,
        }
        for row in rows
    }


_KEYWORD_TOKEN = re.compile(r"[A-Za-z0-9]+|[\u4e00-\u9fff]+")


def _keyword_tokens(query: str) -> list[str]:
    """把中文长句拆成词/二元组，用于 tsvector 失效时的子串兜底。"""
    tokens: list[str] = []
    for match in _KEYWORD_TOKEN.finditer(query):
        segment = match.group()
        if segment.isascii() or len(segment) <= 2:
            tokens.append(segment)
        else:
            tokens.extend(segment[index:index + 2] for index in range(len(segment) - 1))
    ordered: list[str] = []
    for token in tokens:
        if token not in ordered:
            ordered.append(token)
    return ordered[:20]


def _keyword_hits(
    session: Session, query: str, limit: int, payload: Any
) -> dict[uuid.UUID, dict[str, Any]]:
    # tsvector 使用 simple 词典，中文分词效果有限，因此并上 ILIKE 子串匹配兜底。
    # 过滤条件下推到候选阶段，避免“先取全局 top-N 再按空间过滤”导致漏召回。
    tokens = _keyword_tokens(query)
    escaped = [
        token.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        for token in (tokens or [query])
    ]
    likes = [f"%{token}%" for token in escaped]
    rows = session.execute(
        text(
            f"""
            WITH candidates AS (
                SELECT s.segment_id, s.object_id, s.content_text, s.tsv
                FROM dsh.retrieval_segments s
                JOIN dsh.memory_objects o ON o.object_id = s.object_id
                JOIN dsh.retrieval_documents d
                  ON d.document_id = s.document_id
                 AND d.version_no = o.current_version_no
                WHERE {_FILTER_SQL}
            ), matched AS (
                SELECT segment_id, object_id, content_text,
                       ts_rank(tsv, plainto_tsquery('simple', :q)) AS rank
                FROM candidates
                WHERE tsv @@ plainto_tsquery('simple', :q)
                UNION ALL
                SELECT segment_id, object_id, content_text, 0.2 AS rank
                FROM candidates
                WHERE content_text ILIKE ANY(:likes)
            )
            SELECT segment_id, object_id, content_text, max(rank) AS rank
            FROM matched
            GROUP BY segment_id, object_id, content_text
            ORDER BY rank DESC
            LIMIT :n
            """
        ),
        {**_filter_params(payload), "q": query, "likes": likes, "n": limit},
    ).mappings().all()
    return {
        row["segment_id"]: {
            "segment_id": row["segment_id"],
            "object_id": row["object_id"],
            "content_text": row["content_text"],
            "vector_score": 0.0,
            "keyword_score": float(row["rank"]),
        }
        for row in rows
    }


def search(session: Session, actor: uuid.UUID, payload: Any) -> dict[str, Any]:
    started = time.perf_counter()
    candidate_limit = max(payload.limit * 5, 20)

    effective_mode = payload.mode
    degraded = False
    query_model = ""
    merged: dict[uuid.UUID, dict[str, Any]] = {}
    if payload.mode in ("VECTOR", "HYBRID"):
        try:
            query_vector, query_model = embedding.embed(payload.query)
        except AppError as exc:
            if payload.mode == "HYBRID" and (
                exc.constraint == "EMBEDDING-UPSTREAM" or exc.error_code == "SERVICE_UNAVAILABLE"
            ):
                # HYBRID 降级为关键词检索，避免向量服务不可用时整个检索失败
                degraded = True
                effective_mode = "KEYWORD"
                query_vector = []
            else:
                raise
        if query_vector:
            merged.update(
                _vector_hits(session, query_vector, candidate_limit, payload, query_model)
            )
    if effective_mode in ("KEYWORD", "HYBRID"):
        for segment_id, hit in _keyword_hits(
            session, payload.query, candidate_limit, payload
        ).items():
            if segment_id in merged:
                merged[segment_id]["keyword_score"] = hit["keyword_score"]
            else:
                merged[segment_id] = hit

    if not merged:
        return {
            "query": payload.query,
            "mode": payload.mode,
            "effective_mode": effective_mode,
            "degraded": degraded,
            "degraded_reason": "EMBEDDING-UPSTREAM" if degraded else None,
            "took_ms": int((time.perf_counter() - started) * 1000),
            "items": [],
        }

    object_ids = list({hit["object_id"] for hit in merged.values()})
    object_rows = session.execute(
        text(
            f"""
            SELECT o.object_id, o.title, o.object_type, o.space_id, o.current_version_no, o.tags
            FROM dsh.memory_objects o
            WHERE o.object_id = ANY(:ids) AND {_FILTER_SQL}
            """
        ),
        {"ids": [str(v) for v in object_ids], **_filter_params(payload)},
    ).mappings().all()
    object_map = {row["object_id"]: dict(row) for row in object_rows}

    scored: list[dict[str, Any]] = []
    for hit in merged.values():
        meta = object_map.get(hit["object_id"])
        if not meta:
            continue
        if effective_mode == "VECTOR":
            score = hit["vector_score"]
        elif effective_mode == "KEYWORD":
            score = hit["keyword_score"]
        else:
            score = 0.7 * hit["vector_score"] + 0.3 * min(hit["keyword_score"] * 4, 1.0)
        scored.append(
            {
                "object_id": hit["object_id"],
                "title": meta["title"],
                "object_type": meta["object_type"],
                "space_id": meta["space_id"],
                "version_no": meta["current_version_no"],
                "score": round(float(score), 6),
                "snippet": hit["content_text"][:240],
                "provenance": None,
            }
        )

    scored.sort(key=lambda item: item["score"], reverse=True)
    items = scored[: payload.limit]

    if items:
        provenance_rows = session.execute(
            text(
                """
                SELECT DISTINCT ON (object_id) object_id, source_type, source_ref, confidence, recorded_at
                FROM dsh.provenance_records
                WHERE object_id = ANY(:ids)
                ORDER BY object_id, recorded_at DESC
                """
            ),
            {"ids": [str(item["object_id"]) for item in items]},
        ).mappings().all()
        provenance_map = {
            row["object_id"]: {
                "source_type": row["source_type"],
                "source_ref": row["source_ref"],
                "confidence": float(row["confidence"]) if row["confidence"] is not None else None,
                "recorded_at": row["recorded_at"].isoformat(),
            }
            for row in provenance_rows
        }
        for item in items:
            item["provenance"] = provenance_map.get(item["object_id"])

    took_ms = int((time.perf_counter() - started) * 1000)
    common.audit(session, "retrieval.searched", actor, "QUERY", None,
                 {"query_hash": common.content_hash(payload.query),
                  "query_length": len(payload.query), "mode": payload.mode, "degraded": degraded,
                  "hits": len(items), "took_ms": took_ms})
    return {
        "query": payload.query,
        "mode": payload.mode,
        "effective_mode": effective_mode,
        "degraded": degraded,
        "degraded_reason": "EMBEDDING-UPSTREAM" if degraded else None,
        "took_ms": took_ms,
        "items": items,
    }


def rebuild_space_embeddings(
    session: Session, actor: uuid.UUID, space_id: uuid.UUID, *, allow_embedding_failure: bool = False
) -> dict[str, Any]:
    """批量重建空间内所有对象投影（用于维护与嵌入模型切换）。"""
    if not common.can_admin(session, "SPACE", space_id):
        raise error("NOT_AUTHORIZED", "需要空间管理权限", "SPACE-FORBIDDEN")
    object_ids = session.execute(
        text(
            """
            SELECT object_id FROM dsh.memory_objects
            WHERE space_id = :s AND status = 'ACTIVE'
            """
        ),
        {"s": str(space_id)},
    ).scalars().all()
    built = 0
    skipped: list[dict[str, str]] = []
    for object_id in object_ids:
        try:
            with session.begin_nested():
                project_object(
                    session,
                    actor,
                    object_id,
                    None,
                    allow_embedding_failure=allow_embedding_failure,
                )
            built += 1
        except AppError as exc:
            if not allow_embedding_failure:
                raise
            skipped.append(
                {"object_id": str(object_id), "reason": exc.constraint or exc.error_code}
            )
        except Exception:  # noqa: BLE001 - 单个对象失败不影响整个空间
            if not allow_embedding_failure:
                raise
            logger.exception("rebuild projection failed object=%s", object_id)
            skipped.append({"object_id": str(object_id), "reason": "INTERNAL_ERROR"})
    return {"space_id": str(space_id), "rebuilt": built, "skipped": skipped}
