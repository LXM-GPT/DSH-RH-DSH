"""D5 权限路由：授权、决策、交付、数据出站。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ...deps import CurrentPrincipal, authenticate
from ...schemas import (
    DecisionRequest,
    DeliveryRequest,
    EgressAuthCreate,
    EgressDecisionRequest,
    GrantCreate,
    RevokeRequest,
)
from ...services import permissions
from .deps import db, parse_uuid

router = APIRouter(prefix="/v1", tags=["permissions"])


@router.get("/grants")
def list_grants(limit: int = Query(default=50, ge=1, le=200), _: CurrentPrincipal = Depends(authenticate),
                session: Session = Depends(db)) -> dict[str, Any]:
    return {"items": permissions.list_grants(session, limit)}


@router.post("/grants", status_code=201)
def create_grant(
    payload: GrantCreate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return permissions.create_grant(session, principal.principal_id, payload)


@router.post("/grants/{grant_id}/revoke")
def revoke_grant(
    grant_id: str,
    payload: RevokeRequest,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return permissions.revoke_grant(session, principal.principal_id, parse_uuid(grant_id), payload.reason)


@router.post("/access/decisions", status_code=201)
def create_decision(
    payload: DecisionRequest,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return permissions.decide(session, principal.principal_id, payload)


@router.post("/access/deliveries", status_code=201)
def create_delivery(
    payload: DeliveryRequest,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return permissions.deliver(session, principal.principal_id, payload.decision_id, payload.version_no)


@router.post("/egress/authorizations", status_code=201)
def create_egress_authorization(
    payload: EgressAuthCreate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return permissions.create_egress_authorization(session, principal.principal_id, payload)


@router.post("/egress/decisions", status_code=201)
def create_egress_decision(
    payload: EgressDecisionRequest,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return permissions.decide_egress(session, principal.principal_id, payload)
