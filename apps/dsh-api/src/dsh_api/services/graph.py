"""D7 记忆图谱：节点/边聚合、反链与图谱统计（统一经 can_read 过滤）。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import error
from . import common


def _nodes(
    session: Session,
    space_id: uuid.UUID | None,
    object_type: str | None,
    status: str | None,
    limit: int,
) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT o.object_id, o.space_id, s.name AS space_name, s.space_type,
                   o.object_type, o.title, o.status, o.current_version_no, o.tags,
                   o.created_at, o.updated_at,
                   EXISTS (
                       SELECT 1 FROM dsh.object_pins p
                       WHERE p.object_id = o.object_id AND p.principal_id = dsh.current_principal()
                   ) AS pinned
            FROM dsh.memory_objects o
            JOIN dsh.memory_spaces s ON s.space_id = o.space_id
            WHERE o.status <> 'PURGED'
              AND s.status <> 'DELETED'
              AND dsh.can_read_object(o.object_id)
              AND (CAST(:space AS text) IS NULL OR o.space_id = CAST(:space AS uuid))
              AND (CAST(:type AS text) IS NULL OR o.object_type = CAST(:type AS text))
              AND (CAST(:status AS text) IS NULL OR o.status = CAST(:status AS text))
            ORDER BY o.updated_at DESC
            LIMIT :limit
            """
        ),
        {
            "space": str(space_id) if space_id else None,
            "type": object_type,
            "status": status,
            "limit": limit,
        },
    ).mappings().all()
    return [dict(row) for row in rows]


def _edges(session: Session, node_ids: list[str]) -> list[dict[str, Any]]:
    if not node_ids:
        return []
    rows = session.execute(
        text(
            """
            SELECT r.relation_id, r.from_object_id, r.to_object_id, r.relation_type, r.created_at
            FROM dsh.memory_relations r
            WHERE r.status = 'ACTIVE'
              AND r.from_object_id = ANY(:ids)
              AND r.to_object_id = ANY(:ids)
            ORDER BY r.created_at DESC
            """
        ),
        {"ids": node_ids},
    ).mappings().all()
    return [dict(row) for row in rows]


def get_graph(
    session: Session,
    space_id: uuid.UUID | None = None,
    object_type: str | None = None,
    status: str | None = None,
    limit: int = 500,
) -> dict[str, Any]:
    """返回当前主体可见的记忆图谱：节点、边与基础统计。"""
    nodes = _nodes(session, space_id, object_type, status, min(max(limit, 1), 1000))
    node_ids = [str(node["object_id"]) for node in nodes]
    edges = _edges(session, node_ids)

    out_degree = {node_id: 0 for node_id in node_ids}
    in_degree = {node_id: 0 for node_id in node_ids}
    for edge in edges:
        source, target = str(edge["from_object_id"]), str(edge["to_object_id"])
        out_degree[source] = out_degree.get(source, 0) + 1
        in_degree[target] = in_degree.get(target, 0) + 1

    type_counts: dict[str, int] = {}
    space_counts: dict[str, int] = {}
    for node in nodes:
        type_counts[node["object_type"]] = type_counts.get(node["object_type"], 0) + 1
        space_label = node["space_name"] or str(node["space_id"])
        space_counts[space_label] = space_counts.get(space_label, 0) + 1

    payload_nodes = [
        {
            "id": str(node["object_id"]),
            "title": node["title"],
            "object_type": node["object_type"],
            "space_id": str(node["space_id"]),
            "space_name": node["space_name"],
            "space_type": node["space_type"],
            "status": node["status"],
            "version_no": node["current_version_no"],
            "tags": list(node["tags"] or []),
            "pinned": bool(node["pinned"]),
            "created_at": node["created_at"].isoformat(),
            "updated_at": node["updated_at"].isoformat(),
            "degree": out_degree.get(str(node["object_id"]), 0) + in_degree.get(str(node["object_id"]), 0),
            "in_degree": in_degree.get(str(node["object_id"]), 0),
            "out_degree": out_degree.get(str(node["object_id"]), 0),
        }
        for node in nodes
    ]
    payload_edges = [
        {
            "relation_id": str(edge["relation_id"]),
            "source": str(edge["from_object_id"]),
            "target": str(edge["to_object_id"]),
            "relation_type": edge["relation_type"],
            "created_at": edge["created_at"].isoformat(),
        }
        for edge in edges
    ]
    return {
        "nodes": payload_nodes,
        "edges": payload_edges,
        "stats": {
            "nodes": len(payload_nodes),
            "edges": len(payload_edges),
            "isolated": sum(1 for node in payload_nodes if node["degree"] == 0),
            "spaces": len(space_counts),
            "types": type_counts,
            "space_counts": space_counts,
            "truncated": len(payload_nodes) >= min(max(limit, 1), 1000),
        },
        "generated_at": datetime.now(UTC).isoformat(),
    }


def backlinks(session: Session, object_id: uuid.UUID) -> dict[str, Any]:
    """返回指向该对象的所有入边，未授权来源只计数不泄露标题。"""
    if not common.can_read(session, "OBJECT", object_id):
        raise error("NOT_FOUND", "记忆对象不存在或不可见", "OBJECT-NOT-FOUND")
    rows = session.execute(
        text(
            """
            SELECT r.relation_id, r.from_object_id, r.relation_type, r.created_at,
                   fo.title, fo.object_type, fo.space_id, dsh.can_read_object(fo.object_id) AS readable
            FROM dsh.memory_relations r
            LEFT JOIN dsh.memory_objects fo ON fo.object_id = r.from_object_id
            WHERE r.to_object_id = :id AND r.status = 'ACTIVE'
            ORDER BY r.created_at DESC
            """
        ),
        {"id": str(object_id)},
    ).mappings().all()

    items = [
        {
            "relation_id": str(row["relation_id"]),
            "object_id": str(row["from_object_id"]),
            "title": row["title"],
            "object_type": row["object_type"],
            "space_id": str(row["space_id"]) if row["space_id"] else None,
            "relation_type": row["relation_type"],
            "created_at": row["created_at"].isoformat(),
        }
        for row in rows
        if row["readable"] and row["title"] is not None
    ]
    hidden = sum(1 for row in rows if not row["readable"])
    return {"object_id": str(object_id), "items": items, "hidden": hidden, "total": len(rows)}
