"""P2/P3/P4/P5/P11 路由：Provider、Agent、工具。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...deps import CurrentUser, authenticate, db, parse_uuid
from ...schemas import (
    AgentCreate,
    AgentUpdate,
    EndpointCreate,
    ProviderCreate,
    ProviderInvoke,
    ProviderLimits,
    ProviderRoute,
    ToolCreate,
    ToolGrantCreate,
    ToolInvoke,
    ToolRevoke,
)
from ...services import catalog, inference

router = APIRouter(prefix="/v1", tags=["catalog"])


@router.get("/providers")
def list_providers(user: CurrentUser = Depends(authenticate), session: Session = Depends(db)) -> dict[str, Any]:
    return {"items": catalog.list_providers(session, user.user_id)}


@router.post("/providers", status_code=201)
def create_provider(
    payload: ProviderCreate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return catalog.create_provider(session, user.user_id, payload)


@router.post("/providers/{provider_id}/verify")
def verify_provider(
    provider_id: str,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return catalog.verify_provider(session, user.user_id, parse_uuid(provider_id))


@router.post("/providers/{provider_id}/probe")
def probe_provider(
    provider_id: str,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return catalog.probe_provider(session, user.user_id, parse_uuid(provider_id))


@router.patch("/providers/{provider_id}")
def update_provider_limits(
    provider_id: str,
    payload: ProviderLimits,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return inference.update_limits(session, user.user_id, parse_uuid(provider_id), payload)


@router.post("/inference/chat")
def route_chat(
    payload: ProviderRoute,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return inference.route_invoke(session, user.user_id, payload)


@router.post("/providers/{provider_id}/invoke")
def invoke_provider(
    provider_id: str,
    payload: ProviderInvoke,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return inference.invoke(session, user.user_id, parse_uuid(provider_id), payload)


@router.get("/providers/{provider_id}/usage")
def provider_usage(
    provider_id: str,
    days: int = 30,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return inference.usage_summary(session, user.user_id, parse_uuid(provider_id), days)


@router.get("/agents")
def list_agents(user: CurrentUser = Depends(authenticate), session: Session = Depends(db)) -> dict[str, Any]:
    return {"items": catalog.list_agents(session, user.user_id)}


@router.post("/agents", status_code=201)
def create_agent(
    payload: AgentCreate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return catalog.create_agent(session, user.user_id, payload)


@router.patch("/agents/{agent_id}")
def update_agent(
    agent_id: str,
    payload: AgentUpdate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return catalog.update_agent(session, user.user_id, parse_uuid(agent_id), payload)


@router.post("/agents/{agent_id}/endpoints", status_code=201)
def add_endpoint(
    agent_id: str,
    payload: EndpointCreate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return catalog.add_endpoint(session, user.user_id, parse_uuid(agent_id), payload)


@router.get("/tools")
def list_tools(user: CurrentUser = Depends(authenticate), session: Session = Depends(db)) -> dict[str, Any]:
    return {"items": catalog.list_tools(session, user.user_id)}


@router.post("/tools", status_code=201)
def create_tool(
    payload: ToolCreate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return catalog.create_tool(session, user.user_id, payload)


@router.post("/tools/{tool_id}/grants", status_code=201)
def grant_tool(
    tool_id: str,
    payload: ToolGrantCreate,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return catalog.grant_tool(session, user.user_id, parse_uuid(tool_id), payload)


@router.post("/tools/{tool_id}/invoke")
def invoke_tool(
    tool_id: str,
    payload: ToolInvoke,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return catalog.invoke_tool(session, user.user_id, parse_uuid(tool_id), payload)


@router.get("/tools/{tool_id}/invocations")
def list_tool_invocations(
    tool_id: str,
    limit: int = 20,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return {
        "items": catalog.list_tool_invocations(
            session, user.user_id, parse_uuid(tool_id), min(max(limit, 1), 100)
        )
    }


@router.post("/tools/{tool_id}/revoke")
def revoke_tool_grant(
    tool_id: str,
    payload: ToolRevoke,
    user: CurrentUser = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return catalog.revoke_tool_grant(session, user.user_id, parse_uuid(tool_id), payload.agent_id)
