"""Webhook 订阅与 Outbox 投递路由（C3.5/C3.6）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ...deps import CurrentPrincipal, authenticate
from ...schemas import WebhookCreate
from ...services import webhooks
from .deps import db, parse_uuid

router = APIRouter(prefix="/v1", tags=["webhooks"])


@router.get("/webhooks")
def list_subscriptions(
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": webhooks.list_subscriptions(session)}


@router.post("/webhooks", status_code=201)
def create_subscription(
    payload: WebhookCreate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return webhooks.create_subscription(session, principal.principal_id, payload)


@router.delete("/webhooks/{subscription_id}")
def delete_subscription(
    subscription_id: str,
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return webhooks.delete_subscription(session, parse_uuid(subscription_id))


@router.post("/webhooks/dispatch")
def dispatch_outbox(
    limit: int = Query(default=20, ge=1, le=200),
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return webhooks.dispatch(session, limit)


@router.get("/webhooks/deliveries")
def list_deliveries(
    limit: int = Query(default=50, ge=1, le=200),
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": webhooks.list_deliveries(session, limit)}


@router.get("/outbox")
def list_outbox(
    status: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": webhooks.list_events(session, status, limit)}
