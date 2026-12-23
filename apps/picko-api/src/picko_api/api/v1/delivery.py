"""P12/P13/P15 路由：Workspace、文件、成果与审核。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...deps import CurrentUser, authenticate, db, parse_uuid
from ...schemas import (
    ArtifactCreate,
    ArtifactReviewCreate,
    WorkspaceCreate,
    WorkspaceFileRegister,
)
from ...services import delivery

router = APIRouter(prefix="/v1", tags=["delivery"])


@router.get("/projects/{project_id}/workspaces")
def list_workspaces(
    project_id: str,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": delivery.list_workspaces(session, user.user_id, parse_uuid(project_id))}


@router.post("/projects/{project_id}/workspaces", status_code=201)
def create_workspace(
    project_id: str,
    payload: WorkspaceCreate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return delivery.create_workspace(session, user.user_id, parse_uuid(project_id), payload)


@router.get("/workspaces/{workspace_id}/files")
def list_files(
    workspace_id: str,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": delivery.list_files(session, user.user_id, parse_uuid(workspace_id))}


@router.post("/workspaces/{workspace_id}/files", status_code=201)
def register_file(
    workspace_id: str,
    payload: WorkspaceFileRegister,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return delivery.register_file(session, user.user_id, parse_uuid(workspace_id), payload)


@router.get("/projects/{project_id}/artifacts")
def list_artifacts(
    project_id: str,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": delivery.list_artifacts(session, user.user_id, parse_uuid(project_id))}


@router.post("/projects/{project_id}/artifacts", status_code=201)
def create_artifact(
    project_id: str,
    payload: ArtifactCreate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return delivery.create_artifact(session, user.user_id, parse_uuid(project_id), payload)


@router.post("/artifacts/{artifact_id}/reviews", status_code=201)
def review_artifact(
    artifact_id: str,
    payload: ArtifactReviewCreate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return delivery.review_artifact(session, user.user_id, parse_uuid(artifact_id), payload)
