"""D7 记忆图谱路由：图谱、反链。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ...deps import CurrentPrincipal, authenticate
from ...services import graph
from .deps import db, parse_uuid

router = APIRouter(prefix="/v1", tags=["graph"])


@router.get("/graph")
def get_graph(
    space_id: str | None = None,
    object_type: str | None = None,
    status: str | None = None,
    limit: int = Query(default=500, ge=1, le=2000),
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return graph.get_graph(
        session,
        parse_uuid(space_id) if space_id else None,
        object_type,
        status,
        limit,
    )


@router.get("/objects/{object_id}/backlinks")
def get_backlinks(
    object_id: str,
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return graph.backlinks(session, parse_uuid(object_id))
