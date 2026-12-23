"""D3/D7/D8/D9/D12/D13/D14 记忆对象与派生能力路由。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ...deps import CurrentPrincipal, authenticate
from ...errors import error
from ...schemas import (
    AgentBindingSet,
    AssetRegister,
    AssetUpload,
    ImportRequest,
    ObjectCreate,
    ObjectUpdate,
    PresignRequest,
    ProposalCreate,
    ProposalDecision,
    ProvenanceCreate,
    PublishRequest,
    RelationCreate,
    RollbackRequest,
    SnapshotCreate,
    TransferRequest,
    TransformRequest,
)
from ...services import (
    assets,
    common,
    evolution,
    identity,
    lifecycle,
    misc,
    objects,
    proposals,
    transformation,
)
from .deps import db, parse_uuid

router = APIRouter(prefix="/v1", tags=["memory"])


@router.get("/objects")
def list_objects(
    space_id: str | None = None,
    object_type: str | None = None,
    status: str | None = None,
    tag: str | None = None,
    pinned: bool | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    items = objects.list_objects(
        session, parse_uuid(space_id) if space_id else None, object_type, status, limit, offset, tag, pinned
    )
    return {"items": items, "limit": limit, "offset": offset}


@router.get("/tags")
def list_tags(
    space_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": objects.list_tags(session, parse_uuid(space_id) if space_id else None, limit)}


@router.get("/pins")
def list_pins(
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": objects.list_pins(session, principal.principal_id)}


@router.put("/objects/{object_id}/pin")
def pin_object(
    object_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return objects.set_pin(session, principal.principal_id, parse_uuid(object_id), True)


@router.delete("/objects/{object_id}/pin")
def unpin_object(
    object_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return objects.set_pin(session, principal.principal_id, parse_uuid(object_id), False)


@router.post("/objects", status_code=201)
def create_object(
    payload: ObjectCreate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
    idempotency_key: str | None = Header(default=None),
) -> dict[str, Any]:
    actor_type = identity.whoami(session, principal.principal_id)["principal_type"]
    return objects.create_object(session, principal.principal_id, actor_type, payload, idempotency_key)


@router.get("/objects/{object_id}")
def get_object(object_id: str, _: CurrentPrincipal = Depends(authenticate),
               session: Session = Depends(db)) -> dict[str, Any]:
    return objects.get_object(session, parse_uuid(object_id))


@router.patch("/objects/{object_id}")
def update_object(
    object_id: str,
    payload: ObjectUpdate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
    idempotency_key: str | None = Header(default=None),
) -> dict[str, Any]:
    actor_type = identity.whoami(session, principal.principal_id)["principal_type"]
    return objects.append_version(
        session, principal.principal_id, actor_type, parse_uuid(object_id), payload, idempotency_key
    )


@router.delete("/objects/{object_id}")
def archive_object(object_id: str, principal: CurrentPrincipal = Depends(authenticate),
                   session: Session = Depends(db)) -> dict[str, Any]:
    return objects.archive_object(session, principal.principal_id, parse_uuid(object_id))


@router.post("/objects/{object_id}/restore")
def restore_object(object_id: str, principal: CurrentPrincipal = Depends(authenticate),
                   session: Session = Depends(db)) -> dict[str, Any]:
    return lifecycle.restore_object(session, principal.principal_id, parse_uuid(object_id))


@router.post("/objects/{object_id}/transfer")
def transfer_object(
    object_id: str,
    payload: TransferRequest,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return lifecycle.transfer_ownership(
        session, principal.principal_id, parse_uuid(object_id),
        payload.new_owner_principal_id, payload.reason,
    )


@router.get("/objects/{object_id}/versions")
def list_versions(object_id: str, _: CurrentPrincipal = Depends(authenticate),
                  session: Session = Depends(db)) -> dict[str, Any]:
    return {"items": objects.list_versions(session, parse_uuid(object_id))}


@router.get("/objects/{object_id}/versions/diff")
def diff_versions(
    object_id: str,
    from_version: int,
    to_version: int,
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return evolution.diff_versions(session, parse_uuid(object_id), from_version, to_version)


@router.post("/objects/{object_id}/rollback")
def rollback_object(
    object_id: str,
    payload: RollbackRequest,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    actor_type = identity.whoami(session, principal.principal_id)["principal_type"]
    return evolution.rollback(
        session,
        principal.principal_id,
        actor_type,
        parse_uuid(object_id),
        payload.version_no,
        payload.change_summary,
    )


@router.get("/objects/{object_id}/versions/{version_no}")
def get_version(object_id: str, version_no: int, _: CurrentPrincipal = Depends(authenticate),
                session: Session = Depends(db)) -> dict[str, Any]:
    return objects.get_version(session, parse_uuid(object_id), version_no)


@router.get("/objects/{object_id}/snapshots")
def list_snapshots(object_id: str, _: CurrentPrincipal = Depends(authenticate),
                   session: Session = Depends(db)) -> dict[str, Any]:
    return {"items": evolution.list_snapshots(session, parse_uuid(object_id))}


@router.post("/objects/{object_id}/snapshots", status_code=201)
def create_snapshot(
    object_id: str,
    payload: SnapshotCreate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return evolution.create_snapshot(session, principal.principal_id, parse_uuid(object_id), payload.label)


@router.post("/snapshots/{snapshot_id}/restore")
def restore_snapshot(
    snapshot_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    actor_type = identity.whoami(session, principal.principal_id)["principal_type"]
    return evolution.restore_snapshot(session, principal.principal_id, actor_type, parse_uuid(snapshot_id))


@router.post("/objects/{object_id}/publish", status_code=201)
def publish_object(
    object_id: str,
    payload: PublishRequest,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return objects.publish_object(
        session, principal.principal_id, parse_uuid(object_id), payload.target_space_id, payload.title
    )


@router.get("/objects/{object_id}/relations")
def list_relations(object_id: str, _: CurrentPrincipal = Depends(authenticate),
                   session: Session = Depends(db)) -> dict[str, Any]:
    return {"items": objects.list_relations(session, parse_uuid(object_id))}


@router.post("/objects/{object_id}/relations", status_code=201)
def create_relation(
    object_id: str,
    payload: RelationCreate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    source_id = parse_uuid(object_id)
    if payload.from_object_id and payload.from_object_id != source_id:
        raise error("VALIDATION_FAILED", "路径对象与请求体 from_object_id 不一致", "RELATION-SOURCE")
    return objects.create_relation(
        session, principal.principal_id, source_id, payload.to_object_id, payload.relation_type
    )


@router.delete("/relations/{relation_id}")
def remove_relation(relation_id: str, principal: CurrentPrincipal = Depends(authenticate),
                    session: Session = Depends(db)) -> dict[str, Any]:
    return objects.remove_relation(session, principal.principal_id, parse_uuid(relation_id))


@router.get("/objects/{object_id}/provenance")
def list_provenance(object_id: str, _: CurrentPrincipal = Depends(authenticate),
                    session: Session = Depends(db)) -> dict[str, Any]:
    return {"items": objects.list_provenance(session, parse_uuid(object_id))}


@router.post("/objects/{object_id}/provenance", status_code=201)
def add_provenance(
    object_id: str,
    payload: ProvenanceCreate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return objects.add_provenance(session, principal.principal_id, parse_uuid(object_id), payload)


@router.post("/objects/{object_id}/enrich")
def enrich_object(object_id: str, principal: CurrentPrincipal = Depends(authenticate),
                  session: Session = Depends(db)) -> dict[str, Any]:
    return transformation.enrich(session, principal.principal_id, parse_uuid(object_id))


@router.get("/objects/{object_id}/duplicates")
def detect_duplicates(object_id: str, _: CurrentPrincipal = Depends(authenticate),
                      session: Session = Depends(db)) -> dict[str, Any]:
    return transformation.duplicates(session, parse_uuid(object_id))


@router.post("/objects/{object_id}/assets/upload", status_code=201)
def upload_asset(
    object_id: str,
    payload: AssetUpload,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return assets.upload_asset(session, principal.principal_id, parse_uuid(object_id), payload)


@router.get("/assets/{asset_id}/download")
def download_asset(asset_id: str, _: CurrentPrincipal = Depends(authenticate),
                   session: Session = Depends(db)) -> FileResponse:
    path, row = assets.resolve_asset(session, parse_uuid(asset_id))
    return FileResponse(path, media_type=row["mime_type"], filename=path.name)


@router.post("/objects/{object_id}/transformation-runs", status_code=201)
def create_transformation_run(
    object_id: str,
    payload: TransformRequest,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    payload.object_id = parse_uuid(object_id)
    return misc.create_transformation_run(session, principal.principal_id, payload)


@router.get("/objects/{object_id}/transformation-runs")
def list_transformation_runs(object_id: str, _: CurrentPrincipal = Depends(authenticate),
                             session: Session = Depends(db)) -> dict[str, Any]:
    return {"items": misc.list_transformation_runs(session, parse_uuid(object_id))}


@router.post("/objects/{object_id}/assets/presign")
def presign_asset(
    object_id: str,
    payload: PresignRequest,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    payload.object_id = parse_uuid(object_id)
    return misc.presign_upload(session, principal.principal_id, payload)


@router.post("/objects/{object_id}/assets", status_code=201)
def register_asset(
    object_id: str,
    payload: AssetRegister,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    payload.object_id = parse_uuid(object_id)
    return misc.register_asset(session, principal.principal_id, payload)


@router.get("/objects/{object_id}/assets")
def list_assets(object_id: str, _: CurrentPrincipal = Depends(authenticate),
                session: Session = Depends(db)) -> dict[str, Any]:
    return {"items": misc.list_assets(session, parse_uuid(object_id))}


@router.put("/agents/{agent_id}/bindings")
def set_agent_binding(
    agent_id: str,
    payload: AgentBindingSet,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return misc.set_agent_binding(session, principal.principal_id, parse_uuid(agent_id), payload)


@router.get("/agents/{agent_id}/bindings")
def get_agent_binding(agent_id: str, _: CurrentPrincipal = Depends(authenticate),
                      session: Session = Depends(db)) -> dict[str, Any]:
    target = parse_uuid(agent_id)
    if not common.can_manage_principal(session, target):
        raise error("NOT_FOUND", "Agent 绑定不存在", "BINDING-NOT-FOUND")
    return misc.get_agent_binding(session, target)


@router.post("/objects/{object_id}/proposals", status_code=201)
def propose_change(
    object_id: str,
    payload: ProposalCreate,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    actor_type = identity.whoami(session, principal.principal_id)["principal_type"]
    return proposals.propose(
        session, principal.principal_id, actor_type, parse_uuid(object_id), payload
    )


@router.get("/objects/{object_id}/proposals")
def list_object_proposals(
    object_id: str,
    status: str | None = None,
    _: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": proposals.list_proposals(session, parse_uuid(object_id), status)}


@router.post("/proposals/{proposal_id}/decide")
def decide_proposal(
    proposal_id: str,
    payload: ProposalDecision,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    actor_type = identity.whoami(session, principal.principal_id)["principal_type"]
    return proposals.decide(
        session, principal.principal_id, actor_type, parse_uuid(proposal_id), payload
    )


@router.get("/export")
def export_memory(
    space_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return proposals.export_objects(
        session,
        principal.principal_id,
        parse_uuid(space_id) if space_id else None,
        min(max(limit, 1), 500),
    )


@router.post("/import", status_code=201)
def import_memory(
    payload: ImportRequest,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    actor_type = identity.whoami(session, principal.principal_id)["principal_type"]
    return proposals.import_objects(session, principal.principal_id, actor_type, payload)
