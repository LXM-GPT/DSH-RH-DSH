"""D1/D15 认证与主体管理。"""

from __future__ import annotations

import hmac
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from ... import security
from ...db import session_scope
from ...deps import CurrentPrincipal, authenticate, require_scope
from ...errors import error
from ...schemas import (
    CredentialSet,
    LoginRequest,
    PrincipalCreate,
    PrincipalUpdate,
    RefreshRequest,
    TokenCreate,
    TokenPair,
)
from ...services import identity, tokens
from ...services.identity import DEFAULT_SCOPES
from ..v1.deps import actor, db, parse_uuid

router = APIRouter(prefix="/v1", tags=["identity"])


@router.post("/auth/register", status_code=201)
def register(
    payload: PrincipalCreate,
    x_bootstrap_secret: str | None = Header(default=None),
) -> dict[str, Any]:
    from ...config import settings

    if not x_bootstrap_secret or not hmac.compare_digest(
        x_bootstrap_secret, settings.dsh_bootstrap_secret
    ):
        raise error("NOT_AUTHORIZED", "引导口令不正确", "AUTH-BOOTSTRAP")
    with session_scope() as session:
        principal = identity.create_principal(
            session, payload.principal_type, payload.display_name, payload.password, payload.scopes
        )
        tokens = identity.login(session, str(principal["principal_id"]), payload.password)
    return {"principal": principal, "tokens": tokens}


@router.post("/auth/login")
def login(payload: LoginRequest) -> dict[str, Any]:
    with session_scope() as session:
        return identity.login(session, payload.identifier, payload.password, payload.ttl_seconds)


@router.post("/auth/refresh")
def refresh(payload: RefreshRequest) -> dict[str, Any]:
    with session_scope() as session:
        return identity.refresh(session, payload.refresh_token)


@router.post("/auth/revoke")
def revoke(principal: CurrentPrincipal = Depends(authenticate), session: Session = Depends(db)) -> dict[str, Any]:
    count = identity.revoke_sessions(session, principal.principal_id)
    return {"revoked": count}


@router.get("/auth/whoami")
def whoami(principal: CurrentPrincipal = Depends(authenticate), session: Session = Depends(db)) -> dict[str, Any]:
    data = identity.whoami(session, principal.principal_id)
    data["principal_id"] = str(data["principal_id"])
    data["scopes"] = list(principal.scopes)
    return data


@router.get("/principals")
def list_principals(
    principal_type: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {
        "items": identity.list_principals(
            session, principal.principal_id, principal_type, limit
        )
    }


@router.post("/principals", status_code=201)
def create_agent_principal(
    payload: PrincipalCreate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    require_scope(principal, "memory:admin")
    actor_type = identity.whoami(session, principal.principal_id)["principal_type"]
    if actor_type != "HUMAN":
        raise error("NOT_AUTHORIZED", "只有人类可以创建 Agent/Persona/Service 主体", "PRINCIPAL-FORBIDDEN")
    if payload.principal_type == "HUMAN":
        raise error("VALIDATION_FAILED", "人类账号请通过注册引导创建", "PRINCIPAL-TYPE")
    effective = security.normalize_scopes(
        payload.scopes, DEFAULT_SCOPES[payload.principal_type]
    )
    security.assert_scope_subset(effective, principal.scopes)
    return identity.create_principal(
        session,
        payload.principal_type,
        payload.display_name,
        payload.password,
        effective,
        owner_principal_id=principal.principal_id,
    )


@router.get("/principals/{principal_id}")
def get_principal(
    principal_id: str,
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    data = identity.get_visible_principal(session, parse_uuid(principal_id))
    data["principal_id"] = str(data["principal_id"])
    return data


@router.patch("/principals/{principal_id}")
def update_principal(
    principal_id: str,
    payload: PrincipalUpdate,
    ctx: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    target = parse_uuid(principal_id)
    if target != ctx.principal_id:
        require_scope(ctx, "memory:admin")
        # 非本人目标只能是当前人类名下的 Agent，由服务层 can_manage_principal 校验
    data = identity.update_principal(
        session,
        target,
        ctx.principal_id,
        payload.display_name,
        payload.status,
        payload.scopes,
        ctx.scopes,
    )
    data["principal_id"] = str(data["principal_id"])
    return data


@router.post("/principals/{principal_id}/credentials")
def rotate_credential(
    principal_id: str,
    payload: CredentialSet,
    ctx: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    target = parse_uuid(principal_id)
    if target != ctx.principal_id:
        require_scope(ctx, "memory:admin")
    identity.set_credential(session, target, ctx.principal_id, payload.password)
    return {"principal_id": str(target), "status": "ROTATED"}


# ---------------------------------------------------------------------------
# API 访问令牌（客户端长期凭据）
# ---------------------------------------------------------------------------
@router.post("/tokens", status_code=201)
def create_token(
    payload: TokenCreate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return tokens.create_token(
        session, principal.principal_id, principal.scopes, payload
    )


@router.get("/tokens")
def list_tokens(
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": tokens.list_tokens(session, principal.principal_id)}


@router.post("/tokens/{token_id}/revoke")
def revoke_token(
    token_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return tokens.revoke_token(
        session, principal.principal_id, principal.scopes, parse_uuid(token_id)
    )


# 兼容 OpenAPI 生成：显式声明 TokenPair 供客户端类型推导
__all__ = ["router", "TokenPair", "actor", "uuid"]
