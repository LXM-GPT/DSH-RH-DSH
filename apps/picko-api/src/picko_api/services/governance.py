"""P14 项目治理：Leader 决策与用户审批。"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import error
from .projects import emit_event, project_or_404, require_owner


def create_decision(session: Session, user_id: uuid.UUID, project_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    project = project_or_404(session, user_id, project_id)
    status = {"LOW": "APPROVED", "MEDIUM": "PROPOSED", "HIGH": "PENDING_USER"}[payload.risk_level]
    row = session.execute(
        text(
            """
            INSERT INTO picko.leader_decisions
                (project_id, agent_id, topic, proposal, rationale, risk_level, status, decided_by,
                 decided_at)
            VALUES (:p, :a, :t, :prop, :r, :risk, :s, :by,
                    CASE WHEN :s = 'APPROVED' THEN now() ELSE NULL END)
            RETURNING decision_id, topic, proposal, rationale, risk_level, status, created_at
            """
        ),
        {
            "p": str(project_id),
            "a": str(payload.agent_id) if payload.agent_id else str(project["leader_agent_id"] or "") or None,
            "t": payload.topic,
            "prop": payload.proposal,
            "r": payload.rationale,
            "risk": payload.risk_level,
            "s": status,
            "by": "LEADER_AUTONOMY" if status == "APPROVED" else None,
        },
    ).mappings().one()

    if status == "PENDING_USER":
        session.execute(
            text(
                """
                INSERT INTO picko.approval_requests(project_id, subject_kind, subject_id, requested_by, reason)
                VALUES (:p, 'DECISION', :s, 'LEADER', :reason)
                """
            ),
            {
                "p": str(project_id),
                "s": str(row["decision_id"]),
                "reason": f"高风险决策需要用户审批：{payload.topic}",
            },
        )
    emit_event(session, project_id, "DECISION", row["decision_id"], "decision.created",
               {"risk_level": payload.risk_level, "status": status})
    return dict(row)


def list_decisions(session: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> list[dict[str, Any]]:
    project_or_404(session, user_id, project_id)
    rows = session.execute(
        text(
            """
            SELECT decision_id, agent_id, topic, proposal, rationale, risk_level, status,
                   decided_by, created_at, decided_at
            FROM picko.leader_decisions WHERE project_id = :p ORDER BY created_at DESC
            """
        ),
        {"p": str(project_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def resolve_decision(session: Session, user_id: uuid.UUID, decision_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT decision_id, project_id, status, risk_level FROM picko.leader_decisions
            WHERE decision_id = :d
            """
        ),
        {"d": str(decision_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "决策不存在", "DECISION-NOT-FOUND")
    require_owner(session, user_id, row["project_id"])
    if row["status"] not in ("PROPOSED", "PENDING_USER"):
        raise error("CONFLICT", "该决策不处于待处理状态", "DECISION-STATE")
    session.execute(
        text(
            """
            UPDATE picko.leader_decisions
            SET status = :s, decided_by = :by, decided_at = now()
            WHERE decision_id = :d
            """
        ),
        {"s": payload.status, "by": f"USER:{user_id}", "d": str(decision_id)},
    )
    emit_event(session, row["project_id"], "DECISION", decision_id, "decision.resolved",
               {"status": payload.status, "rationale": payload.rationale})
    return {"decision_id": str(decision_id), "status": payload.status}


def create_approval(session: Session, user_id: uuid.UUID, project_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    project_or_404(session, user_id, project_id)
    row = session.execute(
        text(
            """
            INSERT INTO picko.approval_requests(project_id, subject_kind, subject_id, requested_by, reason)
            VALUES (:p, :k, :s, :by, :r)
            RETURNING approval_id, subject_kind, subject_id, status, created_at
            """
        ),
        {
            "p": str(project_id),
            "k": payload.subject_kind,
            "s": str(payload.subject_id),
            "by": payload.requested_by,
            "r": payload.reason,
        },
    ).mappings().one()
    return dict(row)


def list_approvals(session: Session, user_id: uuid.UUID, project_id: uuid.UUID) -> list[dict[str, Any]]:
    project_or_404(session, user_id, project_id)
    rows = session.execute(
        text(
            """
            SELECT approval_id, subject_kind, subject_id, requested_by, reason, status,
                   decided_by, created_at, decided_at
            FROM picko.approval_requests WHERE project_id = :p ORDER BY created_at DESC
            """
        ),
        {"p": str(project_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def resolve_approval(session: Session, user_id: uuid.UUID, approval_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT approval_id, project_id, subject_kind, subject_id, status
            FROM picko.approval_requests WHERE approval_id = :a
            """
        ),
        {"a": str(approval_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "审批请求不存在", "APPROVAL-NOT-FOUND")
    require_owner(session, user_id, row["project_id"])
    if row["status"] != "PENDING":
        raise error("CONFLICT", "审批请求已处理", "APPROVAL-DONE")

    status = "APPROVED" if payload.approve else "REJECTED"
    session.execute(
        text(
            """
            UPDATE picko.approval_requests
            SET status = :s, decided_by = :u, decided_at = now()
            WHERE approval_id = :a
            """
        ),
        {"s": status, "u": str(user_id), "a": str(approval_id)},
    )
    if row["subject_kind"] == "DECISION":
        session.execute(
            text(
                """
                UPDATE picko.leader_decisions
                SET status = :s, decided_by = :by, decided_at = now()
                WHERE decision_id = :d AND status = 'PENDING_USER'
                """
            ),
            {"s": "APPROVED" if payload.approve else "REJECTED", "by": f"USER:{user_id}",
             "d": str(row["subject_id"])},
        )
    emit_event(session, row["project_id"], "APPROVAL", approval_id, "approval.resolved",
               {"status": status, "reason": payload.reason})
    return {"approval_id": str(approval_id), "status": status}
