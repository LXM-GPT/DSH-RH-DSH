from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ProviderKind = Literal["MODEL_API", "WEB_AI", "AGENT_RUNTIME", "DESKTOP_APP", "EXTERNAL_AGENT"]
TaskStatus = Literal["BACKLOG", "READY", "ASSIGNED", "IN_PROGRESS", "REVIEW", "DONE", "FAILED", "CANCELLED"]
RiskLevel = Literal["LOW", "MEDIUM", "HIGH"]


class RegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=120)
    display_name: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    identifier: str
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "Bearer"
    expires_at: datetime


class ProviderCreate(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    kind: ProviderKind
    adapter: str = Field(min_length=2, max_length=64)
    base_url: str | None = None
    api_key: str | None = None
    capabilities: list[str] = Field(default_factory=list)


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=20000)


class ProviderInvoke(BaseModel):
    model: str | None = None
    messages: list[ChatMessage] = Field(min_length=1, max_length=50)
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1, le=8192)


class ProviderLimits(BaseModel):
    monthly_token_limit: int | None = Field(default=None, ge=0)
    cost_per_1k_prompt: float | None = Field(default=None, ge=0)
    cost_per_1k_completion: float | None = Field(default=None, ge=0)
    default_model: str | None = None


class ProviderRoute(ProviderInvoke):
    provider_ids: list[uuid.UUID] | None = Field(default=None, max_length=10)


class ProviderOut(BaseModel):
    provider_id: uuid.UUID
    name: str
    kind: str
    adapter: str
    base_url: str | None
    status: str
    has_credential: bool
    last_verified_at: datetime | None
    created_at: datetime


class AgentCreate(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    persona: str | None = None
    description: str | None = None
    runtime_kind: str | None = None
    provider_id: uuid.UUID | None = None
    model_name: str | None = None
    endpoint_kind: ProviderKind | None = None
    capability_tags: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)


class AgentUpdate(BaseModel):
    persona: str | None = None
    description: str | None = None
    status: Literal["ACTIVE", "DISABLED"] | None = None
    provider_id: uuid.UUID | None = None
    model_name: str | None = None
    runtime_kind: str | None = None


class EndpointCreate(BaseModel):
    kind: ProviderKind
    address: str = Field(min_length=1, max_length=512)
    auth_mode: str = "TOKEN"


class ProjectCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    goal: str = Field(min_length=2, max_length=2000)
    constraints: str | None = None
    success_criteria: str | None = None
    leader_agent_id: uuid.UUID | None = None


class ProjectStatusUpdate(BaseModel):
    status: Literal["DRAFT", "ACTIVE", "PAUSED", "ARCHIVED", "TERMINATED"]
    reason: str | None = None


class MemberAdd(BaseModel):
    member_kind: Literal["USER", "AGENT"]
    member_id: uuid.UUID
    role: Literal["LEADER", "REVIEWER", "VERIFIER", "MEMBER"] = "MEMBER"


class TaskCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str | None = None
    acceptance_criteria: str | None = None
    priority: int = Field(default=3, ge=1, le=5)
    parent_task_id: uuid.UUID | None = None
    risk_level: RiskLevel = "LOW"
    depends_on: list[uuid.UUID] = Field(default_factory=list)


class TaskUpdate(BaseModel):
    status: TaskStatus | None = None
    assignee_kind: Literal["USER", "AGENT"] | None = None
    assignee_id: uuid.UUID | None = None
    priority: int | None = Field(default=None, ge=1, le=5)


class DecomposeRequest(BaseModel):
    items: list[TaskCreate] = Field(min_length=1, max_length=20)


class DecisionCreate(BaseModel):
    topic: str = Field(min_length=2, max_length=200)
    proposal: str = Field(min_length=2, max_length=4000)
    rationale: str | None = None
    risk_level: RiskLevel = "LOW"
    agent_id: uuid.UUID | None = None


class DecisionResolve(BaseModel):
    status: Literal["APPROVED", "REJECTED"]
    rationale: str | None = None


class ApprovalCreate(BaseModel):
    subject_kind: Literal["DECISION", "TASK", "ARTIFACT"]
    subject_id: uuid.UUID
    reason: str | None = None
    requested_by: str = "LEADER"


class ApprovalResolve(BaseModel):
    approve: bool
    reason: str | None = None


class ToolCreate(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    kind: Literal["MCP", "HTTP", "LOCAL"]
    description: str | None = None
    input_schema: dict[str, Any] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)
    version: str = "v1"


class ToolGrantCreate(BaseModel):
    agent_id: uuid.UUID
    permissions: list[str] = Field(default_factory=lambda: ["INVOKE"])


class ToolRevoke(BaseModel):
    agent_id: uuid.UUID


class ToolInvoke(BaseModel):
    agent_id: uuid.UUID
    task_id: uuid.UUID | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class WorkspaceFileRegister(BaseModel):
    path: str = Field(min_length=1, max_length=512)
    sha256: str = Field(min_length=32, max_length=64)
    byte_size: int = Field(default=0, ge=0)


class ArtifactCreate(BaseModel):
    task_id: uuid.UUID | None = None
    workspace_id: uuid.UUID | None = None
    kind: Literal["CODE", "DOCUMENT", "DESIGN", "DATASET", "REPORT", "OTHER"] = "DOCUMENT"
    title: str = Field(min_length=2, max_length=200)
    uri: str = Field(min_length=1, max_length=512)
    sha256: str | None = None
    submitted_by_kind: Literal["USER", "AGENT"] = "USER"
    submitted_by_id: uuid.UUID


class ArtifactReviewCreate(BaseModel):
    reviewer_kind: Literal["USER", "AGENT"]
    reviewer_id: uuid.UUID
    verdict: Literal["ACCEPT", "REJECT", "REQUEST_CHANGES"]
    comments: str | None = None


class CollaborationEventCreate(BaseModel):
    event_type: Literal["DELEGATION", "MESSAGE", "DELIVERY", "CONTEXT_SHARE",
                        "DISCUSSION", "CONFLICT", "INTEGRATION"]
    task_id: uuid.UUID | None = None
    from_agent_id: uuid.UUID | None = None
    to_agent_id: uuid.UUID | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class DshLinkCreate(BaseModel):
    dsh_principal_id: uuid.UUID
    dsh_space_id: uuid.UUID | None = None


class MemoryPushRequest(BaseModel):
    agent_id: uuid.UUID
    title: str = Field(min_length=2, max_length=200)
    content: str = Field(min_length=1, max_length=8000)
