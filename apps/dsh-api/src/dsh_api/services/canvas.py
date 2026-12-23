"""记忆画布：自由布局的卡片视图（Obsidian Canvas 风格，仅所有者可见）。"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import error
from . import common


def list_boards(session: Session, actor: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT b.board_id, b.name, b.description, b.created_at, b.updated_at,
                   count(c.card_id) AS card_count
            FROM dsh.canvas_boards b
            LEFT JOIN dsh.canvas_cards c ON c.board_id = b.board_id
            WHERE b.owner_principal_id = :p
            GROUP BY b.board_id
            ORDER BY b.updated_at DESC
            """
        ),
        {"p": str(actor)},
    ).mappings().all()
    return [dict(row) for row in rows]


def create_board(session: Session, actor: uuid.UUID, payload: Any) -> dict[str, Any]:
    existing = session.execute(
        text(
            """
            SELECT board_id FROM dsh.canvas_boards
            WHERE owner_principal_id = :p AND lower(name) = lower(:n)
            """
        ),
        {"p": str(actor), "n": payload.name},
    ).scalar_one_or_none()
    if existing:
        raise error("CONFLICT", "已存在同名画布", "CANVAS-NAME")
    row = session.execute(
        text(
            """
            INSERT INTO dsh.canvas_boards(owner_principal_id, name, description)
            VALUES (:p, :n, :d)
            RETURNING board_id, name, description, created_at, updated_at
            """
        ),
        {"p": str(actor), "n": payload.name, "d": payload.description},
    ).mappings().one()
    common.audit(session, "canvas.board.created", actor, "CANVAS", row["board_id"],
                 {"name": payload.name})
    result = dict(row)
    result["card_count"] = 0
    return result


def _require_owned(session: Session, actor: uuid.UUID, board_id: uuid.UUID) -> None:
    owned = session.execute(
        text(
            """
            SELECT board_id FROM dsh.canvas_boards
            WHERE board_id = :b AND owner_principal_id = :p
            """
        ),
        {"b": str(board_id), "p": str(actor)},
    ).scalar_one_or_none()
    if not owned:
        raise error("NOT_FOUND", "画布不存在或无权访问", "CANVAS-NOT-FOUND")


def delete_board(session: Session, actor: uuid.UUID, board_id: uuid.UUID) -> dict[str, Any]:
    _require_owned(session, actor, board_id)
    session.execute(
        text("DELETE FROM dsh.canvas_boards WHERE board_id = :b"), {"b": str(board_id)}
    )
    common.audit(session, "canvas.board.deleted", actor, "CANVAS", board_id, None)
    return {"board_id": str(board_id), "deleted": True}


def get_board(session: Session, actor: uuid.UUID, board_id: uuid.UUID) -> dict[str, Any]:
    _require_owned(session, actor, board_id)
    board = session.execute(
        text(
            """
            SELECT board_id, name, description, created_at, updated_at
            FROM dsh.canvas_boards WHERE board_id = :b
            """
        ),
        {"b": str(board_id)},
    ).mappings().one()
    cards = session.execute(
        text(
            """
            SELECT c.card_id, c.object_id, c.text_note, c.x, c.y, c.width, c.height, c.color,
                   c.created_at, c.updated_at,
                   o.title AS object_title, o.object_type, o.status AS object_status,
                   o.space_id, s.name AS space_name,
                   left(v.content_text, 240) AS content_preview
            FROM dsh.canvas_cards c
            LEFT JOIN dsh.memory_objects o ON o.object_id = c.object_id
            LEFT JOIN dsh.memory_spaces s ON s.space_id = o.space_id
            LEFT JOIN dsh.memory_object_versions v
                   ON v.object_id = o.object_id AND v.version_no = o.current_version_no
            WHERE c.board_id = :b
            ORDER BY c.created_at
            """
        ),
        {"b": str(board_id)},
    ).mappings().all()
    payload = dict(board)
    payload["cards"] = [
        {
            "card_id": str(card["card_id"]),
            "object_id": str(card["object_id"]) if card["object_id"] else None,
            "text_note": card["text_note"],
            "x": float(card["x"]),
            "y": float(card["y"]),
            "width": float(card["width"]),
            "height": float(card["height"]),
            "color": card["color"],
            "object_title": card["object_title"],
            "object_type": card["object_type"],
            "object_status": card["object_status"],
            "space_id": str(card["space_id"]) if card["space_id"] else None,
            "space_name": card["space_name"],
            "content_preview": card["content_preview"] or "",
            "readable": card["object_id"] is None or card["object_title"] is not None,
            "created_at": card["created_at"].isoformat(),
            "updated_at": card["updated_at"].isoformat(),
        }
        for card in cards
    ]
    return payload


def add_card(session: Session, actor: uuid.UUID, board_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    _require_owned(session, actor, board_id)
    if payload.object_id is None and not (payload.text_note or "").strip():
        raise error("VALIDATION_FAILED", "卡片需要关联对象或填写便签文本", "CANVAS-CARD-EMPTY")
    if payload.object_id is not None and not common.can_read(session, "OBJECT", payload.object_id):
        raise error("NOT_FOUND", "记忆对象不存在或不可见", "OBJECT-NOT-FOUND")
    row = session.execute(
        text(
            """
            INSERT INTO dsh.canvas_cards
                (board_id, object_id, text_note, x, y, width, height, color)
            VALUES (:b, :o, :t, :x, :y, :w, :h, :c)
            RETURNING card_id, object_id, text_note, x, y, width, height, color, created_at, updated_at
            """
        ),
        {
            "b": str(board_id),
            "o": str(payload.object_id) if payload.object_id else None,
            "t": payload.text_note,
            "x": payload.x,
            "y": payload.y,
            "w": payload.width,
            "h": payload.height,
            "c": payload.color,
        },
    ).mappings().one()
    session.execute(
        text("UPDATE dsh.canvas_boards SET updated_at = now() WHERE board_id = :b"),
        {"b": str(board_id)},
    )
    common.audit(session, "canvas.card.added", actor, "CANVAS", board_id,
                 {"card_id": str(row["card_id"]), "object_id": str(row["object_id"]) if row["object_id"] else None})
    return _card_payload(row)


def _card_payload(row: Any) -> dict[str, Any]:
    return {
        "card_id": str(row["card_id"]),
        "object_id": str(row["object_id"]) if row["object_id"] else None,
        "text_note": row["text_note"],
        "x": float(row["x"]),
        "y": float(row["y"]),
        "width": float(row["width"]),
        "height": float(row["height"]),
        "color": row["color"],
        "created_at": row["created_at"].isoformat(),
        "updated_at": row["updated_at"].isoformat(),
    }


def _require_card(session: Session, actor: uuid.UUID, card_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT c.card_id, c.board_id
            FROM dsh.canvas_cards c
            JOIN dsh.canvas_boards b ON b.board_id = c.board_id
            WHERE c.card_id = :c AND b.owner_principal_id = :p
            """
        ),
        {"c": str(card_id), "p": str(actor)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "卡片不存在或无权访问", "CANVAS-CARD-NOT-FOUND")
    return dict(row)


def update_card(session: Session, actor: uuid.UUID, card_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    card = _require_card(session, actor, card_id)
    row = session.execute(
        text(
            """
            UPDATE dsh.canvas_cards
            SET x = coalesce(:x, x),
                y = coalesce(:y, y),
                width = coalesce(:w, width),
                height = coalesce(:h, height),
                color = coalesce(:c, color),
                text_note = coalesce(:t, text_note),
                updated_at = now()
            WHERE card_id = :card
            RETURNING card_id, object_id, text_note, x, y, width, height, color, created_at, updated_at
            """
        ),
        {
            "x": payload.x,
            "y": payload.y,
            "w": payload.width,
            "h": payload.height,
            "c": payload.color,
            "t": payload.text_note,
            "card": str(card_id),
        },
    ).mappings().one()
    session.execute(
        text("UPDATE dsh.canvas_boards SET updated_at = now() WHERE board_id = :b"),
        {"b": str(card["board_id"])},
    )
    common.audit(session, "canvas.card.updated", actor, "CANVAS", card["board_id"],
                 {"card_id": str(card_id)})
    return _card_payload(row)


def delete_card(session: Session, actor: uuid.UUID, card_id: uuid.UUID) -> dict[str, Any]:
    card = _require_card(session, actor, card_id)
    session.execute(
        text("DELETE FROM dsh.canvas_cards WHERE card_id = :c"), {"c": str(card_id)}
    )
    session.execute(
        text("UPDATE dsh.canvas_boards SET updated_at = now() WHERE board_id = :b"),
        {"b": str(card["board_id"])},
    )
    common.audit(session, "canvas.card.deleted", actor, "CANVAS", card["board_id"],
                 {"card_id": str(card_id)})
    return {"card_id": str(card_id), "deleted": True}
