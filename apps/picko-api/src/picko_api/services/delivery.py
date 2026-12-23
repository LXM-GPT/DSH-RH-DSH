"""P12 Workspace / P13 成果 / P15 审核 / P17 监控 / P18 DSH 集成。"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import settings
from ..errors import error
from .projects import emit_event, project_or_404


def create_workspace(session: Session, user_id: uuid.UUID, project_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    project_or_404(session, user_id, project_id)
    row = session.execute(
        text(
            """
            INSERT INTO picko.workspaces(project_id, name) VALUES (:p, :n)
            RETURNING workspace_id, project_id, name, status, created_at
            """
        ),
        {"p": str(project_id), "n": payload.name},
    ).mappings().one()
    return dict(row)


def list_workspaces(session: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> list[dict[str, Any]]:
    project_or_404(session, user_id, project_id)
    rows = session.execute(
        text(
            """
            SELECT w.workspace_id, w.name, w.status, w.created_at,
                   (SELECT count(*) FROM picko.workspace_files f WHERE f.workspace_id = w.workspace_id) AS file_count
            FROM picko.workspaces w WHERE w.project_id = :p ORDER BY w.created_at
            """
        ),
        {"p": str(project_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def register_file(session: Session, user_id: uuid.UUID, workspace_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    workspace = session.execute(
        text("SELECT project_id, status FROM picko.workspaces WHERE workspace_id = :w"),
        {"w": str(workspace_id)},
    ).mappings().first()
    if not workspace:
        raise error("NOT_FOUND", "Workspace 不存在", "WORKSPACE-NOT-FOUND")
    project_or_404(session, user_id, workspace["project_id"])
    if workspace["status"] != "ACTIVE":
        raise error("CONFLICT", "Workspace 已归档", "WORKSPACE-ARCHIVED")
    row = session.execute(
        text(
            """
            INSERT INTO picko.workspace_files(workspace_id, path, sha256, byte_size)
            VALUES (:w, :path, :sha, :size)
            ON CONFLICT (workspace_id, path)
            DO UPDATE SET sha256 = EXCLUDED.sha256, byte_size = EXCLUDED.byte_size,
                          version = picko.workspace_files.version + 1, updated_at = now()
            RETURNING file_id, workspace_id, path, sha256, byte_size, version, updated_at
            """
        ),
        {"w": str(workspace_id), "path": payload.path, "sha": payload.sha256, "size": payload.byte_size},
    ).mappings().one()
    return dict(row)


def list_files(session: Session, user_id: uuid.UUID, workspace_id: uuid.UUID) -> list[dict[str, Any]]:
    workspace = session.execute(
        text("SELECT project_id FROM picko.workspaces WHERE workspace_id = :w"),
        {"w": str(workspace_id)},
    ).scalar_one_or_none()
    if not workspace:
        raise error("NOT_FOUND", "Workspace 不存在", "WORKSPACE-NOT-FOUND")
    project_or_404(session, user_id, workspace)
    rows = session.execute(
        text(
            """
            SELECT file_id, path, sha256, byte_size, version, updated_at
            FROM picko.workspace_files WHERE workspace_id = :w ORDER BY path
            """
        ),
        {"w": str(workspace_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def create_artifact(session: Session, user_id: uuid.UUID, project_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    project_or_404(session, user_id, project_id)
    row = session.execute(
        text(
            """
            INSERT INTO picko.artifacts
                (project_id, task_id, workspace_id, kind, title, uri, sha256, submitted_by_kind, submitted_by_id)
            VALUES (:p, :t, :w, :k, :title, :uri, :sha, :sk, :sid)
            RETURNING artifact_id, project_id, task_id, kind, title, uri, status, created_at
            """
        ),
        {
            "p": str(project_id),
            "t": str(payload.task_id) if payload.task_id else None,
            "w": str(payload.workspace_id) if payload.workspace_id else None,
            "k": payload.kind,
            "title": payload.title,
            "uri": payload.uri,
            "sha": payload.sha256,
            "sk": payload.submitted_by_kind,
            "sid": str(payload.submitted_by_id),
        },
    ).mappings().one()
    emit_event(session, project_id, "ARTIFACT", row["artifact_id"], "artifact.submitted",
               {"kind": payload.kind, "title": payload.title})
    return dict(row)


def list_artifacts(session: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> list[dict[str, Any]]:
    project_or_404(session, user_id, project_id)
    rows = session.execute(
        text(
            """
            SELECT artifact_id, task_id, kind, title, uri, status, submitted_by_kind,
                   submitted_by_id, created_at
            FROM picko.artifacts WHERE project_id = :p ORDER BY created_at DESC
            """
        ),
        {"p": str(project_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def review_artifact(session: Session, user_id: uuid.UUID, artifact_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    artifact = session.execute(
        text("SELECT artifact_id, project_id, status FROM picko.artifacts WHERE artifact_id = :a"),
        {"a": str(artifact_id)},
    ).mappings().first()
    if not artifact:
        raise error("NOT_FOUND", "成果不存在", "ARTIFACT-NOT-FOUND")
    project_or_404(session, user_id, artifact["project_id"])
    new_status = {"ACCEPT": "ACCEPTED", "REJECT": "REJECTED", "REQUEST_CHANGES": "IN_REVIEW"}[payload.verdict]
    session.execute(
        text(
            """
            INSERT INTO picko.artifact_reviews(artifact_id, reviewer_kind, reviewer_id, verdict, comments)
            VALUES (:a, :k, :r, :v, :c)
            """
        ),
        {
            "a": str(artifact_id),
            "k": payload.reviewer_kind,
            "r": str(payload.reviewer_id),
            "v": payload.verdict,
            "c": payload.comments,
        },
    )
    session.execute(
        text("UPDATE picko.artifacts SET status = :s WHERE artifact_id = :a"),
        {"s": new_status, "a": str(artifact_id)},
    )
    emit_event(session, artifact["project_id"], "ARTIFACT", artifact_id, "artifact.reviewed",
               {"verdict": payload.verdict, "status": new_status})
    return {"artifact_id": str(artifact_id), "status": new_status}


def monitor(session: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> dict[str, Any]:
    project_or_404(session, user_id, project_id)
    task_stats = session.execute(
        text(
            """
            SELECT status, count(*) AS count FROM picko.tasks WHERE project_id = :p GROUP BY status
            """
        ),
        {"p": str(project_id)},
    ).mappings().all()
    artifact_stats = session.execute(
        text(
            """
            SELECT status, count(*) AS count FROM picko.artifacts WHERE project_id = :p GROUP BY status
            """
        ),
        {"p": str(project_id)},
    ).mappings().all()
    agents = session.execute(
        text(
            """
            SELECT a.agent_id, a.name, a.success_count, a.failure_count,
                   (SELECT count(*) FROM picko.tasks t
                     WHERE t.assignee_kind = 'AGENT' AND t.assignee_id = a.agent_id
                       AND t.status IN ('ASSIGNED','IN_PROGRESS')) AS active_tasks
            FROM picko.project_members m
            JOIN picko.agents a ON a.agent_id = m.member_id AND m.member_kind = 'AGENT'
            WHERE m.project_id = :p
            """
        ),
        {"p": str(project_id)},
    ).mappings().all()
    events = session.execute(
        text(
            """
            SELECT event_id, subject_kind, subject_id, event_type, payload, created_at
            FROM picko.execution_events WHERE project_id = :p
            ORDER BY created_at DESC LIMIT 30
            """
        ),
        {"p": str(project_id)},
    ).mappings().all()
    return {
        "project_id": str(project_id),
        "tasks": [dict(r) for r in task_stats],
        "artifacts": [dict(r) for r in artifact_stats],
        "agents": [dict(r) for r in agents],
        "events": [dict(r) for r in events],
    }


def link_agent(session: Session, user_id: uuid.UUID, agent_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    owns = session.execute(
        text("SELECT 1 FROM picko.agents WHERE agent_id = :a AND owner_user_id = :u"),
        {"a": str(agent_id), "u": str(user_id)},
    ).scalar()
    if not owns:
        raise error("NOT_FOUND", "Agent 不存在", "AGENT-NOT-FOUND")
    row = session.execute(
        text(
            """
            INSERT INTO picko.dsh_links(agent_id, dsh_principal_id, dsh_space_id)
            VALUES (:a, :p, :s)
            ON CONFLICT (agent_id, dsh_principal_id)
            DO UPDATE SET dsh_space_id = EXCLUDED.dsh_space_id, status = 'ACTIVE'
            RETURNING link_id, agent_id, dsh_principal_id, dsh_space_id, status, created_at
            """
        ),
        {
            "a": str(agent_id),
            "p": str(payload.dsh_principal_id),
            "s": str(payload.dsh_space_id) if payload.dsh_space_id else None,
        },
    ).mappings().one()
    return dict(row)


def push_memory(session: Session, user_id: uuid.UUID, project_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    project = project_or_404(session, user_id, project_id)
    link = session.execute(
        text(
            """
            SELECT dsh_principal_id, dsh_space_id FROM picko.dsh_links
            WHERE agent_id = :a AND status = 'ACTIVE'
            """
        ),
        {"a": str(payload.agent_id)},
    ).mappings().first()
    if not link:
        return {"delivered": False, "reason": "DSH_LINK_MISSING",
                "detail": "该 Agent 尚未关联 DSH 主体"}
    if not settings.dsh_api_token:
        # P18.16：DSH 不可用或未配置时降级，不影响项目主流程
        return {"delivered": False, "reason": "DSH_NOT_CONFIGURED",
                "detail": "未配置 DSH 服务令牌，记忆提交已降级"}
    if not link["dsh_space_id"]:
        return {"delivered": False, "reason": "DSH_SPACE_MISSING",
                "detail": "关联记录缺少 DSH 空间 ID"}

    body = {
        "space_id": str(link["dsh_space_id"]),
        "object_type": "EXPERIENCE",
        "title": payload.title,
        "content": {
            "text": payload.content,
            "project_id": str(project_id),
            "project_name": project["name"],
        },
    }
    try:
        response = httpx.post(
            f"{settings.dsh_api_base_url.rstrip('/')}/v1/objects",
            json=body,
            headers={"Authorization": f"Bearer {settings.dsh_api_token}"},
            timeout=10.0,
            trust_env=False,
        )
        if response.status_code >= 400:
            return {"delivered": False, "reason": "DSH_REJECTED", "detail": response.text[:300]}
        data = response.json()
        return {"delivered": True, "dsh_object_id": str(data.get("object_id")), "reason": "OK"}
    except Exception as exc:
        return {"delivered": False, "reason": "DSH_UNAVAILABLE", "detail": str(exc)[:300]}
