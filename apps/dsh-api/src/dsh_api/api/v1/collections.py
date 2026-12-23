"""对象集合路由：按主题组织记忆（收藏是单条标记，集合是多条编组）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...deps import CurrentPrincipal, authenticate
from ...schemas import CollectionCreate, CollectionItemAdd
from ...services import collections
from .deps import db, parse_uuid

router = APIRouter(prefix="/v1", tags=["collections"])


@router.get("/collections")
def list_collections(
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": collections.list_collections(session, principal.principal_id)}


@router.post("/collections", status_code=201)
def create_collection(
    payload: CollectionCreate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return collections.create_collection(session, principal.principal_id, payload)


@router.delete("/collections/{collection_id}")
def delete_collection(
    collection_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return collections.delete_collection(session, principal.principal_id, parse_uuid(collection_id))


@router.get("/collections/{collection_id}/items")
def list_collection_items(
    collection_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {
        "items": collections.list_items(session, principal.principal_id, parse_uuid(collection_id))
    }


@router.post("/collections/{collection_id}/items", status_code=201)
def add_collection_item(
    collection_id: str,
    payload: CollectionItemAdd,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return collections.add_item(
        session, principal.principal_id, parse_uuid(collection_id), payload.object_id
    )


@router.delete("/collections/{collection_id}/items/{object_id}")
def remove_collection_item(
    collection_id: str,
    object_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return collections.remove_item(
        session, principal.principal_id, parse_uuid(collection_id), parse_uuid(object_id)
    )
