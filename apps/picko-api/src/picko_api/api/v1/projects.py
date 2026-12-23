"""P6-P10/P14/P17/P18 路由：项目、团队、任务、编排、治理、监控、DSH 集成。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...deps import CurrentUser, authenticate, db, parse_uuid
from ...schemas import (
    ApprovalCreate,
    ApprovalResolve,
    CollaborationEventCreate,
    DecisionCreate,
    DecisionResolve,
    DecomposeRequest,
    DshLinkCreate,
    MemberAdd,
    MemoryPushRequest,
    ProjectCreate,
    ProjectStatusUpdate,
    TaskCreate,
    TaskUpdate,
)
from ...services import delivery, governance, projects

router = APIRouter(prefix="/v1", tags=["projects"])


@router.get("/projects")
def list_projects(user: CurrentUser = Depends(authenticate), session: Session = Depends(db)) -> dict[str, Any]:
    return {"items": projects.list_projects(session, user.user_id)}


@router.post("/projects", status_code=201)
def create_project(
    payload: ProjectCreate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return projects.create_project(session, user.user_id, payload)


@router.get("/projects/{project_id}")
def get_project(
    project_id: str,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return projects.get_project(session, user.user_id, parse_uuid(project_id))


@router.patch("/projects/{project_id}/status")
def update_project_status(
    project_id: str,
    payload: ProjectStatusUpdate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return projects.update_status(session, user.user_id, parse_uuid(project_id), payload.status, payload.reason)


@router.get("/projects/{project_id}/members")
def list_members(
    project_id: str,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    projects.project_or_404(session, user.user_id, parse_uuid(project_id))
    return {"items": projects.list_members(session, parse_uuid(project_id))}


@router.post("/projects/{project_id}/members", status_code=201)
def add_member(
    project_id: str,
    payload: MemberAdd,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return projects.add_member(session, user.user_id, parse_uuid(project_id), payload)


@router.get("/projects/{project_id}/tasks")
def list_tasks(
    project_id: str,
    status: str | None = None,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": projects.list_tasks(session, user.user_id, parse_uuid(project_id), status)}


@router.post("/projects/{project_id}/tasks", status_code=201)
def create_task(
    project_id: str,
    payload: TaskCreate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return projects.create_task(session, user.user_id, parse_uuid(project_id), payload)


@router.patch("/tasks/{task_id}")
def update_task(
    task_id: str,
    payload: TaskUpdate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return projects.update_task(session, user.user_id, parse_uuid(task_id), payload)


@router.post("/tasks/{task_id}/decompose", status_code=201)
def decompose_task(
    task_id: str,
    payload: DecomposeRequest,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return projects.decompose(session, user.user_id, parse_uuid(task_id), payload)


@router.get("/tasks/{task_id}/events")
def task_events(
    task_id: str,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": projects.task_events(session, user.user_id, parse_uuid(task_id))}


@router.post("/projects/{project_id}/orchestration/plan")
def orchestration_plan(
    project_id: str,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return projects.plan(session, user.user_id, parse_uuid(project_id))


@router.post("/projects/{project_id}/orchestration/dispatch")
def orchestration_dispatch(
    project_id: str,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return projects.dispatch(session, user.user_id, parse_uuid(project_id))


@router.post("/projects/{project_id}/orchestration/run")
def orchestration_run(
    project_id: str,
    max_rounds: int = 5,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return projects.run_orchestration(session, user.user_id, parse_uuid(project_id), max_rounds)


@router.post("/projects/{project_id}/collaboration-events", status_code=201)
def collaboration_event(
    project_id: str,
    payload: CollaborationEventCreate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return projects.collaboration_event(session, user.user_id, parse_uuid(project_id), payload)


@router.get("/projects/{project_id}/decisions")
def list_decisions(
    project_id: str,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": governance.list_decisions(session, user.user_id, parse_uuid(project_id))}


@router.post("/projects/{project_id}/decisions", status_code=201)
def create_decision(
    project_id: str,
    payload: DecisionCreate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return governance.create_decision(session, user.user_id, parse_uuid(project_id), payload)


@router.post("/decisions/{decision_id}/resolve")
def resolve_decision(
    decision_id: str,
    payload: DecisionResolve,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return governance.resolve_decision(session, user.user_id, parse_uuid(decision_id), payload)


@router.get("/projects/{project_id}/approvals")
def list_approvals(
    project_id: str,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": governance.list_approvals(session, user.user_id, parse_uuid(project_id))}


@router.post("/projects/{project_id}/approvals", status_code=201)
def create_approval(
    project_id: str,
    payload: ApprovalCreate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return governance.create_approval(session, user.user_id, parse_uuid(project_id), payload)


@router.post("/approvals/{approval_id}/resolve")
def resolve_approval(
    approval_id: str,
    payload: ApprovalResolve,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return governance.resolve_approval(session, user.user_id, parse_uuid(approval_id), payload)


@router.get("/projects/{project_id}/monitor")
def monitor(
    project_id: str,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return delivery.monitor(session, user.user_id, parse_uuid(project_id))


@router.post("/agents/{agent_id}/dsh-link", status_code=201)
def link_agent(
    agent_id: str,
    payload: DshLinkCreate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return delivery.link_agent(session, user.user_id, parse_uuid(agent_id), payload)


@router.post("/projects/{project_id}/memory/push")
def push_memory(
    project_id: str,
    payload: MemoryPushRequest,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return delivery.push_memory(session, user.user_id, parse_uuid(project_id), payload)
