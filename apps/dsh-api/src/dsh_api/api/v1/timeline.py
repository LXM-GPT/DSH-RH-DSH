"""时间流 / 每日笔记路由：日历聚合与日记对象 get-or-create。"""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...deps import CurrentPrincipal, authenticate
from ...services import identity, timeline
from .deps import db, parse_uuid

router = APIRouter(prefix="/v1", tags=["timeline"])


class DailyNoteCreate(BaseModel):
    space_id: str | None = None


@router.get("/timeline")
def get_timeline(
    start: date,
    end: date,
    space_id: str | None = None,
    object_type: str | None = None,
    limit: int = Query(default=500, ge=1, le=2000),
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return timeline.timeline(
        session,
        start,
        end,
        parse_uuid(space_id) if space_id else None,
        object_type,
        limit,
    )


@router.get("/daily-notes/{day}")
def get_daily_note(
    day: date,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {
        "date": day.isoformat(),
        "object": timeline.find_daily_note(session, principal.principal_id, day),
    }


@router.post("/daily-notes/{day}")
def ensure_daily_note(
    day: date,
    payload: DailyNoteCreate | None = None,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return timeline.ensure_daily_note(
        session,
        principal.principal_id,
        identity.whoami(session, principal.principal_id)["principal_type"],
        day,
        parse_uuid(payload.space_id) if payload and payload.space_id else None,
    )
