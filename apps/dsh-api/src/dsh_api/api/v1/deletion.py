"""D11 删除编排路由。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...deps import CurrentPrincipal, authenticate
from ...schemas import DeletionCreate
from ...services import deletion
from .deps import db, parse_uuid

router = APIRouter(prefix="/v1/deletions", tags=["deletion"])


@router.post("", status_code=201)
def create_deletion(
    payload: DeletionCreate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return deletion.create_request(
        session, principal.principal_id, payload.target_kind, payload.target_id, payload.reason
    )


@router.get("/{request_id}")
def get_deletion(request_id: str, _: CurrentPrincipal = Depends(authenticate),
                 session: Session = Depends(db)) -> dict[str, Any]:
    return deletion.get_request(session, parse_uuid(request_id))


@router.post("/{request_id}/plan", status_code=201)
def plan_deletion(request_id: str, principal: CurrentPrincipal = Depends(authenticate),
                  session: Session = Depends(db)) -> dict[str, Any]:
    return deletion.plan(session, principal.principal_id, parse_uuid(request_id))


@router.post("/{request_id}/execute", status_code=201)
def execute_deletion(request_id: str, principal: CurrentPrincipal = Depends(authenticate),
                     session: Session = Depends(db)) -> dict[str, Any]:
    return deletion.execute(session, principal.principal_id, parse_uuid(request_id))


@router.post("/{request_id}/verify")
def verify_deletion(request_id: str, principal: CurrentPrincipal = Depends(authenticate),
                    session: Session = Depends(db)) -> dict[str, Any]:
    return deletion.verify(session, principal.principal_id, parse_uuid(request_id))
