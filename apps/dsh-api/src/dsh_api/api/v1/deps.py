from __future__ import annotations

import hmac
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from ...config import settings
from ...db import session_scope
from ...deps import CurrentPrincipal, authenticate
from ...errors import error


def db(principal: CurrentPrincipal = Depends(authenticate)) -> Iterator[Session]:
    with session_scope(principal.principal_id, principal.scopes) as session:
        yield session


def bootstrap_guard(x_bootstrap_secret: str | None = Header(default=None)) -> None:
    if not x_bootstrap_secret or not hmac.compare_digest(
        x_bootstrap_secret, settings.dsh_bootstrap_secret
    ):
        raise error("NOT_AUTHORIZED", "引导口令不正确", "AUTH-BOOTSTRAP")


@dataclass(frozen=True)
class Actor:
    principal: CurrentPrincipal
    session: Session


def actor(
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> Actor:
    return Actor(principal=principal, session=session)


def parse_uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise error("VALIDATION_FAILED", "标识不是合法 UUID", "UUID-INVALID") from None
