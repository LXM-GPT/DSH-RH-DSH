"""D2 Memory Space 路由。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...deps import CurrentPrincipal, authenticate
from ...schemas import MemberAdd, SpaceArchive, SpaceCreate, SpaceMigrate, SpaceUpdate
from ...services import spaces
from .deps import db, parse_uuid

router = APIRouter(prefix="/v1/spaces", tags=["spaces"])


@router.get("")
def list_spaces(
    include_archived: bool = False,
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": spaces.list_spaces(session, include_archived)}


@router.post("", status_code=201)
def create_space(
    payload: SpaceCreate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return spaces.create_space(
        session, principal.principal_id, payload.space_type, payload.name,
        payload.description, payload.parent_space_id,
    )


@router.get("/tree")
def space_tree(
    include_archived: bool = False,
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return spaces.space_tree(session, include_archived)


@router.get("/{space_id}")
def get_space(space_id: str, _: CurrentPrincipal = Depends(authenticate),
              session: Session = Depends(db)) -> dict[str, Any]:
    return spaces.get_space(session, parse_uuid(space_id))


@router.patch("/{space_id}")
def update_space(
    space_id: str,
    payload: SpaceUpdate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return spaces.update_space(
        session, principal.principal_id, parse_uuid(space_id), payload.name, payload.description
    )


@router.post("/{space_id}/archive")
def archive_space(
    space_id: str,
    payload: SpaceArchive,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return spaces.archive_space(session, principal.principal_id, parse_uuid(space_id), payload.reason)


@router.post("/{space_id}/migrate")
def migrate_space(
    space_id: str,
    payload: SpaceMigrate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return spaces.migrate_space(
        session, principal.principal_id, parse_uuid(space_id), payload.target_space_id
    )


@router.delete("/{space_id}")
def delete_space(
    space_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return spaces.delete_space(session, principal.principal_id, parse_uuid(space_id))


@router.get("/{space_id}/members")
def list_members(space_id: str, _: CurrentPrincipal = Depends(authenticate),
                 session: Session = Depends(db)) -> dict[str, Any]:
    return {"items": spaces.list_members(session, parse_uuid(space_id))}


@router.post("/{space_id}/members", status_code=201)
def add_member(
    space_id: str,
    payload: MemberAdd,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return spaces.add_member(
        session, principal.principal_id, parse_uuid(space_id), payload.principal_id, payload.role
    )


@router.delete("/{space_id}/members/{principal_id}", status_code=204)
def remove_member(
    space_id: str,
    principal_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> None:
    spaces.remove_member(session, principal.principal_id, parse_uuid(space_id), parse_uuid(principal_id))
