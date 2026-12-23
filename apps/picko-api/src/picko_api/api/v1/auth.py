"""P1 账户与认证路由。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from ...config import settings
from ...deps import CurrentUser, authenticate, db
from ...errors import error
from ...schemas import LoginRequest, RefreshRequest, RegisterRequest
from ...services import auth

router = APIRouter(prefix="/v1/auth", tags=["auth"])


@router.post("/register", status_code=201)
def register(
    payload: RegisterRequest,
    x_bootstrap_secret: str | None = Header(default=None),
    session: Session = Depends(db),
) -> dict[str, Any]:
    if x_bootstrap_secret != settings.picko_bootstrap_secret:
        raise error("NOT_AUTHORIZED", "引导口令不正确", "AUTH-BOOTSTRAP")
    user = auth.register(session, payload.email, payload.display_name, payload.password)
    tokens = auth.login(session, payload.email, payload.password)
    return {"user": user, "tokens": tokens["tokens"]}


@router.post("/login")
def login(payload: LoginRequest, session: Session = Depends(db)) -> dict[str, Any]:
    return auth.login(session, payload.identifier, payload.password)


@router.post("/refresh")
def refresh(payload: RefreshRequest, session: Session = Depends(db)) -> dict[str, Any]:
    return auth.refresh(session, payload.refresh_token)


@router.get("/whoami")
def whoami(user: CurrentUser = Depends(authenticate), session: Session = Depends(db)) -> dict[str, Any]:
    data = auth.whoami(session, user.user_id)
    data["scopes"] = list(user.scopes)
    return data
