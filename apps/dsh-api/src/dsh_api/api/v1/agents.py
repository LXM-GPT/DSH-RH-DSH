"""AI 记忆观察室路由：Agent 归属、观察室元数据、记忆星图与 Persona 授权门禁。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ...deps import CurrentPrincipal, authenticate
from ...services import agents
from .deps import db, parse_uuid

router = APIRouter(prefix="/v1/agents", tags=["agents"])


@router.get("/mine")
def list_my_agents(
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {"items": agents.list_my_agents(session, principal.principal_id)}


@router.post("/me/organize")
def organize_my_memories(
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return agents.organize(session, principal.principal_id, principal.principal_id)


@router.post("/{agent_id}/claim")
def claim_agent(
    agent_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return agents.claim(session, principal.principal_id, parse_uuid(agent_id))


@router.get("/{agent_id}/observatory")
def agent_observatory(
    agent_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return agents.observatory(session, parse_uuid(agent_id))


@router.get("/{agent_id}/memory-map")
def agent_memory_map(
    agent_id: str,
    limit: int = Query(default=800, ge=1, le=2000),
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return agents.memory_map(session, parse_uuid(agent_id), limit)


@router.get("/{agent_id}/memories/{object_id}")
def agent_memory_card(
    agent_id: str,
    object_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return agents.memory_card(session, parse_uuid(agent_id), parse_uuid(object_id))
