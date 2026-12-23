"""记忆画布路由：画布与卡片 CRUD（自由布局，卡片可引用记忆对象或纯文本）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...deps import CurrentPrincipal, authenticate
from ...schemas import CanvasBoardCreate, CanvasCardCreate, CanvasCardUpdate
from ...services import canvas
from .deps import db, parse_uuid

router = APIRouter(prefix="/v1", tags=["canvas"])


@router.get("/canvas/boards")
def list_boards(
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": canvas.list_boards(session, principal.principal_id)}


@router.post("/canvas/boards", status_code=201)
def create_board(
    payload: CanvasBoardCreate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return canvas.create_board(session, principal.principal_id, payload)


@router.get("/canvas/boards/{board_id}")
def get_board(
    board_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return canvas.get_board(session, principal.principal_id, parse_uuid(board_id))


@router.delete("/canvas/boards/{board_id}")
def delete_board(
    board_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return canvas.delete_board(session, principal.principal_id, parse_uuid(board_id))


@router.post("/canvas/boards/{board_id}/cards", status_code=201)
def add_card(
    board_id: str,
    payload: CanvasCardCreate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return canvas.add_card(session, principal.principal_id, parse_uuid(board_id), payload)


@router.patch("/canvas/cards/{card_id}")
def update_card(
    card_id: str,
    payload: CanvasCardUpdate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return canvas.update_card(session, principal.principal_id, parse_uuid(card_id), payload)


@router.delete("/canvas/cards/{card_id}")
def delete_card(
    card_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return canvas.delete_card(session, principal.principal_id, parse_uuid(card_id))
