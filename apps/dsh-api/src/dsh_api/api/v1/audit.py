"""D11 审计查询与 D16 维护报告。"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from ...deps import CurrentPrincipal, authenticate, require_scope
from ...services import lifecycle, misc
from .deps import db

router = APIRouter(prefix="/v1", tags=["audit"])


@router.get("/audit/events")
def list_events(
    limit: int = Query(default=50, ge=1, le=500),
    subject_kind: str | None = None,
    subject_id: str | None = None,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    require_scope(principal, "audit:read")
    rows = session.execute(
        text(
            """
            SELECT event_id, event_type, actor_principal_id, subject_kind, subject_id,
                   payload, entry_hash, occurred_at
            FROM dsh.audit_events
            WHERE (CAST(:kind AS text) IS NULL OR subject_kind = CAST(:kind AS text))
              AND (CAST(:sid AS text) IS NULL OR subject_id = CAST(:sid AS uuid))
            ORDER BY occurred_at DESC
            LIMIT :limit
            """
        ),
        {"kind": subject_kind, "sid": subject_id, "limit": limit},
    ).mappings().all()
    items = []
    for row in rows:
        item = dict(row)
        item["event_id"] = str(item["event_id"])
        item["payload"] = item["payload"] if isinstance(item["payload"], dict) else json.loads(item["payload"])
        items.append(item)
    return {"items": items}


@router.get("/audit/integrity")
def audit_integrity(
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    require_scope(principal, "audit:read")
    return misc.audit_integrity(session)


@router.get("/maintenance/report")
def maintenance_report(
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    require_scope(principal, "audit:read")
    return misc.maintenance_report(session)


@router.get("/maintenance/metrics")
def maintenance_metrics(
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    require_scope(principal, "audit:read")
    return misc.evaluation_metrics(session)


@router.get("/maintenance/lifecycle")
def lifecycle_stats(
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return lifecycle.stats(session)


@router.post("/maintenance/lifecycle/run")
def lifecycle_run(
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return lifecycle.expire_due(session, principal.principal_id)
