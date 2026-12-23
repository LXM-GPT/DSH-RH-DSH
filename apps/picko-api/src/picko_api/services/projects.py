"""P6 项目 / P7 团队 / P8 任务 / P9 编排 / P10 协作。"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import error

TRANSITIONS: dict[str, set[str]] = {
    "BACKLOG": {"READY", "CANCELLED"},
    "READY": {"ASSIGNED", "IN_PROGRESS", "CANCELLED"},
    "ASSIGNED": {"IN_PROGRESS", "CANCELLED"},
    "IN_PROGRESS": {"REVIEW", "DONE", "FAILED"},
    "REVIEW": {"DONE", "FAILED", "IN_PROGRESS"},
    "FAILED": {"READY", "IN_PROGRESS", "CANCELLED"},
    "DONE": set(),
    "CANCELLED": set(),
}


def emit_event(
    session: Session,
    project_id: uuid.UUID,
    subject_kind: str,
    subject_id: uuid.UUID | None,
    event_type: str,
    payload: dict[str, Any] | None = None,
) -> None:
    session.execute(
        text(
            """
            INSERT INTO picko.execution_events(project_id, subject_kind, subject_id, event_type, payload)
            VALUES (:p, :k, :s, :e, CAST(:payload AS jsonb))
            """
        ),
        {
            "p": str(project_id),
            "k": subject_kind,
            "s": str(subject_id) if subject_id else None,
            "e": event_type,
            "payload": json.dumps(payload or {}, ensure_ascii=False, default=str),
        },
    )


def project_or_404(session: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT p.project_id, p.owner_user_id, p.name, p.goal, p.constraints,
                   p.success_criteria, p.status, p.leader_agent_id, p.created_at, p.updated_at
            FROM picko.projects p
            WHERE p.project_id = :id
              AND (
                p.owner_user_id = :u
                OR EXISTS (
                  SELECT 1 FROM picko.project_members m
                  WHERE m.project_id = p.project_id AND m.member_kind = 'USER' AND m.member_id = :u
                )
              )
            """
        ),
        {"id": str(project_id), "u": str(user_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "项目不存在或无权访问", "PROJECT-NOT-FOUND")
    return dict(row)


def require_owner(session: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> dict[str, Any]:
    project = project_or_404(session, user_id, project_id)
    if project["owner_user_id"] != user_id:
        raise error("NOT_AUTHORIZED", "只有项目所有者可以执行该操作", "PROJECT-FORBIDDEN")
    return project


def create_project(session: Session, user_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            INSERT INTO picko.projects(owner_user_id, name, goal, constraints, success_criteria, leader_agent_id)
            VALUES (:u, :n, :g, :c, :s, :l)
            RETURNING project_id, name, goal, constraints, success_criteria, status,
                      leader_agent_id, created_at
            """
        ),
        {
            "u": str(user_id),
            "n": payload.name,
            "g": payload.goal,
            "c": payload.constraints,
            "s": payload.success_criteria,
            "l": str(payload.leader_agent_id) if payload.leader_agent_id else None,
        },
    ).mappings().one()
    session.execute(
        text(
            """
            INSERT INTO picko.project_members(project_id, member_kind, member_id, role)
            VALUES (:p, 'USER', :u, 'OWNER')
            ON CONFLICT DO NOTHING
            """
        ),
        {"p": str(row["project_id"]), "u": str(user_id)},
    )
    if payload.leader_agent_id:
        session.execute(
            text(
                """
                INSERT INTO picko.project_members(project_id, member_kind, member_id, role)
                VALUES (:p, 'AGENT', :a, 'LEADER')
                ON CONFLICT (project_id, member_kind, member_id)
                DO UPDATE SET role = 'LEADER'
                """
            ),
            {"p": str(row["project_id"]), "a": str(payload.leader_agent_id)},
        )
    emit_event(session, row["project_id"], "PROJECT", row["project_id"], "project.created",
               {"name": payload.name})
    return dict(row)


def list_projects(session: Session, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT p.project_id, p.name, p.goal, p.status, p.leader_agent_id, p.created_at,
                   (SELECT count(*) FROM picko.tasks t WHERE t.project_id = p.project_id) AS task_count,
                   (SELECT count(*) FROM picko.tasks t
                     WHERE t.project_id = p.project_id AND t.status = 'DONE') AS done_count
            FROM picko.projects p
            WHERE p.owner_user_id = :u
               OR EXISTS (SELECT 1 FROM picko.project_members m
                          WHERE m.project_id = p.project_id AND m.member_kind = 'USER' AND m.member_id = :u)
            ORDER BY p.created_at DESC
            """
        ),
        {"u": str(user_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def get_project(session: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> dict[str, Any]:
    project = project_or_404(session, user_id, project_id)
    project["members"] = list_members(session, project_id)
    project["task_stats"] = session.execute(
        text(
            """
            SELECT status, count(*) AS n FROM picko.tasks
            WHERE project_id = :p GROUP BY status
            """
        ),
        {"p": str(project_id)},
    ).mappings().all()
    project["task_stats"] = [dict(r) for r in project["task_stats"]]
    return project


def update_status(session: Session, user_id: uuid.UUID, project_id: uuid.UUID, status: str, reason: str | None) -> dict[str, Any]:
    project = require_owner(session, user_id, project_id)
    if project["status"] in ("ARCHIVED", "TERMINATED") and status not in ("ARCHIVED", "TERMINATED"):
        raise error("CONFLICT", "已归档或终止的项目不可恢复", "PROJECT-TERMINAL")
    session.execute(
        text("UPDATE picko.projects SET status = :s, updated_at = now() WHERE project_id = :p"),
        {"s": status, "p": str(project_id)},
    )
    emit_event(session, project_id, "PROJECT", project_id, "project.status_changed",
               {"from": project["status"], "to": status, "reason": reason})
    return {"project_id": str(project_id), "status": status}


def add_member(session: Session, user_id: uuid.UUID, project_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    require_owner(session, user_id, project_id)
    if payload.member_kind == "AGENT":
        exists = session.execute(
            text("SELECT 1 FROM picko.agents WHERE agent_id = :a AND owner_user_id = :u"),
            {"a": str(payload.member_id), "u": str(user_id)},
        ).scalar()
        if not exists:
            raise error("NOT_FOUND", "Agent 不存在", "AGENT-NOT-FOUND")
    session.execute(
        text(
            """
            INSERT INTO picko.project_members(project_id, member_kind, member_id, role)
            VALUES (:p, :k, :m, :r)
            ON CONFLICT (project_id, member_kind, member_id) DO UPDATE SET role = EXCLUDED.role
            """
        ),
        {"p": str(project_id), "k": payload.member_kind, "m": str(payload.member_id), "r": payload.role},
    )
    if payload.role == "LEADER" and payload.member_kind == "AGENT":
        session.execute(
            text("UPDATE picko.projects SET leader_agent_id = :a WHERE project_id = :p"),
            {"a": str(payload.member_id), "p": str(project_id)},
        )
    emit_event(session, project_id, "PROJECT", project_id, "project.member_added",
               {"kind": payload.member_kind, "id": str(payload.member_id), "role": payload.role})
    return {"project_id": str(project_id), "member_id": str(payload.member_id), "role": payload.role}


def list_members(session: Session, project_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT member_kind, member_id, role, joined_at FROM picko.project_members
            WHERE project_id = :p ORDER BY joined_at
            """
        ),
        {"p": str(project_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 任务
# ---------------------------------------------------------------------------
def _task_row(session: Session, task_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT task_id, project_id, parent_task_id, title, description, acceptance_criteria,
                   priority, status, assignee_kind, assignee_id, risk_level, created_at, updated_at
            FROM picko.tasks WHERE task_id = :t
            """
        ),
        {"t": str(task_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "任务不存在", "TASK-NOT-FOUND")
    return dict(row)


def create_task(session: Session, user_id: uuid.UUID, project_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    project = project_or_404(session, user_id, project_id)
    if project["status"] in ("ARCHIVED", "TERMINATED"):
        raise error("CONFLICT", "项目已终止，不能新建任务", "PROJECT-TERMINAL")
    row = session.execute(
        text(
            """
            INSERT INTO picko.tasks
                (project_id, parent_task_id, title, description, acceptance_criteria, priority, risk_level)
            VALUES (:p, :parent, :t, :d, :a, :pri, :r)
            RETURNING task_id, project_id, parent_task_id, title, priority, status, risk_level, created_at
            """
        ),
        {
            "p": str(project_id),
            "parent": str(payload.parent_task_id) if payload.parent_task_id else None,
            "t": payload.title,
            "d": payload.description,
            "a": payload.acceptance_criteria,
            "pri": payload.priority,
            "r": payload.risk_level,
        },
    ).mappings().one()
    for dependency in payload.depends_on:
        session.execute(
            text(
                """
                INSERT INTO picko.task_dependencies(task_id, depends_on_task_id)
                VALUES (:t, :d) ON CONFLICT DO NOTHING
                """
            ),
            {"t": str(row["task_id"]), "d": str(dependency)},
        )
    session.execute(
        text(
            """
            INSERT INTO picko.task_events(task_id, event_type, actor_kind, actor_id, payload)
            VALUES (:t, 'TASK_CREATED', 'USER', :u, CAST(:p AS jsonb))
            """
        ),
        {"t": str(row["task_id"]), "u": str(user_id), "p": json.dumps({"title": payload.title}, ensure_ascii=False)},
    )
    emit_event(session, project_id, "TASK", row["task_id"], "task.created", {"title": payload.title})
    return dict(row)


def list_tasks(session: Session, user_id: uuid.UUID, project_id: uuid.UUID, status: str | None) -> list[dict[str, Any]]:
    project_or_404(session, user_id, project_id)
    rows = session.execute(
        text(
            """
            SELECT t.task_id, t.parent_task_id, t.title, t.description, t.acceptance_criteria,
                   t.priority, t.status, t.assignee_kind, t.assignee_id, t.risk_level,
                   t.created_at, t.updated_at,
                   coalesce(
                     (SELECT array_agg(d.depends_on_task_id) FROM picko.task_dependencies d
                       WHERE d.task_id = t.task_id), ARRAY[]::uuid[]
                   ) AS depends_on
            FROM picko.tasks t
            WHERE t.project_id = :p AND (CAST(:s AS text) IS NULL OR t.status = CAST(:s AS text))
            ORDER BY t.priority DESC, t.created_at
            """
        ),
        {"p": str(project_id), "s": status},
    ).mappings().all()
    return [dict(r) for r in rows]


def update_task(session: Session, user_id: uuid.UUID, task_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    task = _task_row(session, task_id)
    project_or_404(session, user_id, task["project_id"])

    new_status = payload.status or task["status"]
    if payload.status and payload.status != task["status"]:
        if payload.status not in TRANSITIONS[task["status"]]:
            raise error("CONFLICT", f"不允许从 {task['status']} 变更为 {payload.status}", "TASK-TRANSITION")
        if payload.status in ("IN_PROGRESS", "DONE"):
            pending = session.execute(
                text(
                    """
                    SELECT count(*) FROM picko.task_dependencies d
                    JOIN picko.tasks dep ON dep.task_id = d.depends_on_task_id
                    WHERE d.task_id = :t AND dep.status <> 'DONE'
                    """
                ),
                {"t": str(task_id)},
            ).scalar_one()
            if pending:
                raise error("CONFLICT", "存在未完成的前置任务", "TASK-DEPENDENCY-BLOCKED")

    session.execute(
        text(
            """
            UPDATE picko.tasks
            SET status = :s,
                assignee_kind = coalesce(:ak, assignee_kind),
                assignee_id = coalesce(:aid, assignee_id),
                priority = coalesce(:pri, priority),
                updated_at = now(),
                completed_at = CASE WHEN :s = 'DONE' THEN now() ELSE completed_at END
            WHERE task_id = :t
            """
        ),
        {
            "s": new_status,
            "ak": payload.assignee_kind,
            "aid": str(payload.assignee_id) if payload.assignee_id else None,
            "pri": payload.priority,
            "t": str(task_id),
        },
    )
    session.execute(
        text(
            """
            INSERT INTO picko.task_events(task_id, event_type, actor_kind, actor_id, payload)
            VALUES (:t, 'TASK_UPDATED', 'USER', :u, CAST(:p AS jsonb))
            """
        ),
        {
            "t": str(task_id),
            "u": str(user_id),
            "p": json.dumps({"from": task["status"], "to": new_status}, ensure_ascii=False),
        },
    )
    emit_event(session, task["project_id"], "TASK", task_id, "task.updated",
               {"from": task["status"], "to": new_status})
    return _task_row(session, task_id)


def decompose(session: Session, user_id: uuid.UUID, task_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    parent = _task_row(session, task_id)
    created = []
    for item in payload.items:
        item.parent_task_id = task_id
        if not item.depends_on:
            item.depends_on = [task_id]
        created.append(create_task(session, user_id, parent["project_id"], item))
    session.execute(
        text("UPDATE picko.tasks SET status = 'IN_PROGRESS', updated_at = now() WHERE task_id = :t"),
        {"t": str(task_id)},
    )
    return {"parent_task_id": str(task_id), "children": created}


def task_events(session: Session, user_id: uuid.UUID, task_id: uuid.UUID) -> list[dict[str, Any]]:
    task = _task_row(session, task_id)
    project_or_404(session, user_id, task["project_id"])
    rows = session.execute(
        text(
            """
            SELECT event_id, event_type, actor_kind, actor_id, payload, created_at
            FROM picko.task_events WHERE task_id = :t ORDER BY created_at
            """
        ),
        {"t": str(task_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 编排
# ---------------------------------------------------------------------------
def plan(session: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> dict[str, Any]:
    project_or_404(session, user_id, project_id)
    rows = session.execute(
        text(
            """
            SELECT t.task_id, t.title, t.status, t.priority,
                   coalesce(array_agg(d.depends_on_task_id)
                            FILTER (WHERE d.depends_on_task_id IS NOT NULL), ARRAY[]::uuid[]) AS deps
            FROM picko.tasks t
            LEFT JOIN picko.task_dependencies d ON d.task_id = t.task_id
            WHERE t.project_id = :p AND t.status NOT IN ('DONE','CANCELLED')
            GROUP BY t.task_id
            """
        ),
        {"p": str(project_id)},
    ).mappings().all()

    pending = {row["task_id"]: set(row["deps"]) for row in rows}
    meta = {row["task_id"]: row for row in rows}
    waves: list[list[str]] = []
    resolved: set[uuid.UUID] = set()
    while pending:
        ready = [tid for tid, deps in pending.items() if deps <= resolved]
        if not ready:
            blocked = [str(tid) for tid in pending]
            return {
                "project_id": str(project_id),
                "waves": waves,
                "blocked": blocked,
                "reason": "DEPENDENCY_CYCLE",
            }
        ready.sort(key=lambda tid: (-meta[tid]["priority"], str(tid)))
        waves.append([str(tid) for tid in ready])
        resolved.update(ready)
        for tid in ready:
            pending.pop(tid)
    return {"project_id": str(project_id), "waves": waves, "blocked": []}


def dispatch(session: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> dict[str, Any]:
    project_or_404(session, user_id, project_id)
    agents = session.execute(
        text(
            """
            SELECT a.agent_id, a.name, a.capability_tags,
                   (SELECT count(*) FROM picko.tasks t
                     WHERE t.assignee_kind = 'AGENT' AND t.assignee_id = a.agent_id
                       AND t.status IN ('ASSIGNED','IN_PROGRESS')) AS load
            FROM picko.project_members m
            JOIN picko.agents a ON a.agent_id = m.member_id AND m.member_kind = 'AGENT'
            WHERE m.project_id = :p AND a.status = 'ACTIVE'
            """
        ),
        {"p": str(project_id)},
    ).mappings().all()
    if not agents:
        raise error("CONFLICT", "项目没有可用的 Agent 成员", "NO_AGENT_MEMBER")

    ready_tasks = session.execute(
        text(
            """
            SELECT t.task_id, t.title, t.priority
            FROM picko.tasks t
            WHERE t.project_id = :p AND t.status = 'READY'
              AND NOT EXISTS (
                SELECT 1 FROM picko.task_dependencies d
                JOIN picko.tasks dep ON dep.task_id = d.depends_on_task_id
                WHERE d.task_id = t.task_id AND dep.status <> 'DONE'
              )
            ORDER BY t.priority DESC, t.created_at
            """
        ),
        {"p": str(project_id)},
    ).mappings().all()

    assignments = []
    for task in ready_tasks:
        candidates = sorted(agents, key=lambda a: (a["load"], str(a["agent_id"])))
        chosen = candidates[0]
        session.execute(
            text(
                """
                UPDATE picko.tasks
                SET status = 'ASSIGNED', assignee_kind = 'AGENT', assignee_id = :a, updated_at = now()
                WHERE task_id = :t
                """
            ),
            {"a": str(chosen["agent_id"]), "t": str(task["task_id"])},
        )
        session.execute(
            text(
                """
                INSERT INTO picko.collaboration_events(project_id, task_id, event_type, from_agent_id, to_agent_id, payload)
                VALUES (:p, :t, 'DELEGATION', NULL, :a, CAST(:payload AS jsonb))
                """
            ),
            {
                "p": str(project_id),
                "t": str(task["task_id"]),
                "a": str(chosen["agent_id"]),
                "payload": json.dumps({"task": task["title"], "strategy": "LEAST_LOAD"}, ensure_ascii=False),
            },
        )
        emit_event(session, project_id, "TASK", task["task_id"], "task.dispatched",
                   {"agent_id": str(chosen["agent_id"])})
        assignments.append(
            {"task_id": str(task["task_id"]), "agent_id": str(chosen["agent_id"]), "agent_name": chosen["name"]}
        )
    return {"project_id": str(project_id), "assignments": assignments}


def run_orchestration(
    session: Session, user_id: uuid.UUID, project_id: uuid.UUID, max_rounds: int = 5
) -> dict[str, Any]:
    """串起 plan + dispatch 的闭环，直到没有可派发任务或达到轮次上限。"""
    project_or_404(session, user_id, project_id)
    rounds: list[dict[str, Any]] = []
    for index in range(max_rounds):
        plan_result = plan(session, user_id, project_id)
        if plan_result.get("blocked"):
            rounds.append({"round": index + 1, "waves": plan_result["waves"], "assignments": [],
                           "stopped": "DEPENDENCY_CYCLE"})
            break
        ready_count = session.execute(
            text(
                """
                SELECT count(*) FROM picko.tasks t
                WHERE t.project_id = :p AND t.status = 'READY'
                  AND NOT EXISTS (
                    SELECT 1 FROM picko.task_dependencies d
                    JOIN picko.tasks dep ON dep.task_id = d.depends_on_task_id
                    WHERE d.task_id = t.task_id AND dep.status <> 'DONE'
                  )
                """
            ),
            {"p": str(project_id)},
        ).scalar_one()
        if ready_count == 0:
            rounds.append({"round": index + 1, "waves": plan_result["waves"], "assignments": [],
                           "stopped": "NO_READY_TASK"})
            break
        result = dispatch(session, user_id, project_id)
        rounds.append({"round": index + 1, "waves": plan_result["waves"],
                       "assignments": result["assignments"], "stopped": None})
    emit_event(session, project_id, "PROJECT", project_id, "project.orchestration_run",
               {"rounds": len(rounds)})
    return {
        "project_id": str(project_id),
        "rounds_executed": len(rounds),
        "assigned_total": sum(len(r["assignments"]) for r in rounds),
        "rounds": rounds,
    }


def collaboration_event(session: Session, user_id: uuid.UUID, project_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    project_or_404(session, user_id, project_id)
    row = session.execute(
        text(
            """
            INSERT INTO picko.collaboration_events
                (project_id, task_id, event_type, from_agent_id, to_agent_id, payload)
            VALUES (:p, :t, :e, :f, :to, CAST(:payload AS jsonb))
            RETURNING event_id, event_type, created_at
            """
        ),
        {
            "p": str(project_id),
            "t": str(payload.task_id) if payload.task_id else None,
            "e": payload.event_type,
            "f": str(payload.from_agent_id) if payload.from_agent_id else None,
            "to": str(payload.to_agent_id) if payload.to_agent_id else None,
            "payload": json.dumps(payload.payload, ensure_ascii=False, default=str),
        },
    ).mappings().one()
    return dict(row)
