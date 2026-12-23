from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

PrincipalType = Literal["HUMAN", "AGENT", "PERSONA", "SERVICE"]
SpaceType = Literal["PRIVATE", "PROJECT", "SHARED", "ORGANIZATION"]
ObjectType = Literal["FACT", "PREFERENCE", "EVENT", "EXPERIENCE", "REFLECTION", "KNOWLEDGE", "DOCUMENT", "NOTE"]
RelationType = Literal[
    "PARENT_CHILD", "REFERENCES", "DERIVED_FROM", "SUPERSEDES",
    "SUPPORTS", "CONTRADICTS", "DEPENDS_ON", "VERSION_OF",
]
Operation = Literal["READ", "WRITE", "DELETE", "ADMIN", "EGRESS"]
Permission = Literal["READ", "WRITE", "DELETE", "ADMIN"]


# ---------------------------------------------------------------------------
# D1 身份
# ---------------------------------------------------------------------------
class PrincipalCreate(BaseModel):
    principal_type: PrincipalType = "HUMAN"
    display_name: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    scopes: list[str] | None = None


class PrincipalOut(BaseModel):
    principal_id: uuid.UUID
    principal_type: PrincipalType
    display_name: str
    status: str
    created_at: datetime


class PrincipalUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=64)
    status: Literal["ACTIVE", "DISABLED"] | None = None
    scopes: list[str] | None = None


class CredentialSet(BaseModel):
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    identifier: str = Field(description="主体显示名或 principal_id")
    password: str
    ttl_seconds: int | None = Field(default=None, ge=60, le=86400)


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenCreate(BaseModel):
    principal_id: uuid.UUID | None = None
    client_label: str = Field(min_length=1, max_length=64)
    scopes: list[str] = Field(min_length=1)
    ttl_seconds: int | None = Field(default=None, ge=60, le=31536000)
    expires_at: datetime | None = None


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "Bearer"
    expires_at: datetime
    scopes: list[str]


class WhoAmI(BaseModel):
    principal_id: uuid.UUID
    principal_type: str
    display_name: str
    scopes: list[str]


# ---------------------------------------------------------------------------
# D2 Space
# ---------------------------------------------------------------------------
class SpaceCreate(BaseModel):
    space_type: SpaceType = "PRIVATE"
    name: str = Field(min_length=1, max_length=128)
    description: str | None = None
    parent_space_id: uuid.UUID | None = None


class SpaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None


class SpaceOut(BaseModel):
    space_id: uuid.UUID
    space_type: SpaceType
    name: str
    description: str | None
    owner_principal_id: uuid.UUID
    parent_space_id: uuid.UUID | None
    status: str
    created_at: datetime
    object_count: int = 0


class MemberAdd(BaseModel):
    principal_id: uuid.UUID
    role: Literal["ADMIN", "EDITOR", "VIEWER"] = "VIEWER"


class MemberOut(BaseModel):
    space_id: uuid.UUID
    principal_id: uuid.UUID
    display_name: str
    role: str
    joined_at: datetime


class SpaceArchive(BaseModel):
    reason: str | None = None


class SpaceMigrate(BaseModel):
    target_space_id: uuid.UUID


class WebhookCreate(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    target_url: str = Field(pattern=r"^https?://", max_length=2048)
    secret: str | None = Field(default=None, max_length=128)
    event_types: list[str] = Field(default_factory=list, max_length=50)


# ---------------------------------------------------------------------------
# D3/D9 记忆对象
# ---------------------------------------------------------------------------
class ObjectCreate(BaseModel):
    space_id: uuid.UUID
    object_type: ObjectType = "NOTE"
    title: str = Field(min_length=1, max_length=200)
    content: dict[str, Any] | list[Any] | str
    change_summary: str | None = None
    tags: list[str] = Field(default_factory=list)
    confidence: float | None = Field(default=None, ge=0, le=1)
    expires_at: datetime | None = None


class ObjectUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: dict[str, Any] | list[Any] | str
    change_summary: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    tags: list[str] | None = None


class RollbackRequest(BaseModel):
    version_no: int = Field(ge=1)
    change_summary: str | None = None


class SnapshotCreate(BaseModel):
    label: str | None = Field(default=None, max_length=200)


class ProposalCreate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: dict[str, Any] | list[Any] | str
    change_summary: str | None = Field(default=None, max_length=500)


class ProposalDecision(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=500)


class ImportItem(BaseModel):
    space_id: uuid.UUID
    object_type: ObjectType = "NOTE"
    title: str = Field(min_length=1, max_length=200)
    content: dict[str, Any] | list[Any] | str
    tags: list[str] = Field(default_factory=list)
    change_summary: str | None = None


class ImportRequest(BaseModel):
    items: list[ImportItem] = Field(min_length=1, max_length=50)


class TransferRequest(BaseModel):
    new_owner_principal_id: uuid.UUID
    reason: str | None = Field(default=None, max_length=500)


class AssetUpload(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    mime_type: str = Field(default="application/octet-stream", max_length=120)
    content_base64: str = Field(min_length=1)


class VersionOut(BaseModel):
    version_id: uuid.UUID
    object_id: uuid.UUID
    version_no: int
    content: Any
    content_text: str
    content_hash: str
    change_summary: str | None
    created_by: uuid.UUID
    created_at: datetime


class ObjectOut(BaseModel):
    object_id: uuid.UUID
    space_id: uuid.UUID
    object_type: ObjectType
    title: str
    owner_principal_id: uuid.UUID
    status: str
    current_version_no: int
    created_at: datetime
    updated_at: datetime
    content_text: str | None = None
    content: Any = None


class PublishRequest(BaseModel):
    target_space_id: uuid.UUID
    title: str | None = None


class RelationCreate(BaseModel):
    from_object_id: uuid.UUID | None = None
    to_object_id: uuid.UUID
    relation_type: RelationType


class CollectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = None
    color: str | None = Field(default=None, max_length=32)


class CollectionItemAdd(BaseModel):
    object_id: uuid.UUID


class ProvenanceCreate(BaseModel):
    source_type: Literal["USER_INPUT", "AGENT_OUTPUT", "IMPORT", "TRANSFORMATION", "PUBLICATION", "DERIVATION"]
    source_ref: str | None = None
    source_excerpt: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)


# ---------------------------------------------------------------------------
# D5 权限
# ---------------------------------------------------------------------------
class GrantCreate(BaseModel):
    resource_kind: Literal["OBJECT", "SPACE"]
    resource_id: uuid.UUID
    grantee_principal_id: uuid.UUID
    permissions: list[Permission] = Field(min_length=1)
    expires_at: datetime | None = None


class GrantOut(BaseModel):
    grant_id: uuid.UUID
    resource_kind: str
    resource_id: uuid.UUID
    grantor_principal_id: uuid.UUID
    grantee_principal_id: uuid.UUID
    permissions: list[str]
    status: str
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None


class RevokeRequest(BaseModel):
    reason: str | None = None


class DecisionRequest(BaseModel):
    resource_kind: Literal["OBJECT", "SPACE"]
    resource_id: uuid.UUID
    operation: Operation


class DecisionOut(BaseModel):
    decision_id: uuid.UUID
    decision: str
    reason: str
    factors: dict[str, Any]


class DeliveryRequest(BaseModel):
    decision_id: uuid.UUID
    version_no: int | None = None


class DeliveryOut(BaseModel):
    delivery_id: uuid.UUID
    object_id: uuid.UUID
    version_no: int
    payload_digest: str
    delivered_at: datetime
    content: Any
    provenance: list[dict[str, Any]]


class EgressAuthCreate(BaseModel):
    provider: str = Field(min_length=2, max_length=64)
    purpose: str = Field(min_length=2, max_length=200)
    allowed_scopes: list[str] = Field(default_factory=lambda: ["memory:read"])
    expires_at: datetime | None = None


class EgressDecisionRequest(BaseModel):
    egress_auth_id: uuid.UUID
    object_id: uuid.UUID
    version_no: int | None = None


# ---------------------------------------------------------------------------
# D6 检索
# ---------------------------------------------------------------------------
class DocumentProjectRequest(BaseModel):
    object_id: uuid.UUID
    version_no: int | None = None


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    space_id: uuid.UUID | None = None
    object_type: ObjectType | None = None
    tag: str | None = Field(default=None, max_length=64)
    source_type: str | None = Field(default=None, max_length=32)
    created_after: datetime | None = None
    created_before: datetime | None = None
    limit: int = Field(default=10, ge=1, le=50)
    mode: Literal["VECTOR", "KEYWORD", "HYBRID"] = "HYBRID"


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    space_id: uuid.UUID | None = None
    object_type: ObjectType | None = None
    limit: int = Field(default=5, ge=1, le=12)
    mode: Literal["VECTOR", "KEYWORD", "HYBRID"] = "HYBRID"


class SearchHit(BaseModel):
    object_id: uuid.UUID
    title: str
    object_type: str
    space_id: uuid.UUID
    version_no: int
    score: float
    snippet: str
    provenance: dict[str, Any] | None = None


class SearchResponse(BaseModel):
    query: str
    mode: str
    took_ms: int
    items: list[SearchHit]


# ---------------------------------------------------------------------------
# D11 删除
# ---------------------------------------------------------------------------
class DeletionCreate(BaseModel):
    target_kind: Literal["OBJECT", "SPACE"]
    target_id: uuid.UUID
    reason: str | None = None


# ---------------------------------------------------------------------------
# D12 / D13 / D14
# ---------------------------------------------------------------------------
class TransformRequest(BaseModel):
    object_id: uuid.UUID
    version_no: int | None = None
    run_type: Literal["PARSE", "NORMALIZE", "EXTRACT", "TAG", "RELATE", "DEDUPE", "SUMMARIZE", "COMPRESS", "VALIDATE"]
    provider: str = "internal"
    output_ref: str | None = None


class AssetRegister(BaseModel):
    object_id: uuid.UUID
    bucket: str | None = None
    object_key: str = Field(min_length=1, max_length=512)
    mime_type: str
    byte_size: int = Field(ge=0)
    sha256: str = Field(min_length=32, max_length=64)


class PresignRequest(BaseModel):
    object_id: uuid.UUID
    filename: str = Field(min_length=1, max_length=256)
    mime_type: str
    expires_seconds: int = Field(default=900, ge=60, le=3600)


class AgentBindingSet(BaseModel):
    runtime_kind: str = Field(min_length=1, max_length=64)
    runtime_ref: str | None = None
    model_provider: str | None = None
    model_name: str | None = None


# ---------------------------------------------------------------------------
# 记忆画布（Canvas）
# ---------------------------------------------------------------------------
class CanvasBoardCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=400)


class CanvasCardCreate(BaseModel):
    object_id: uuid.UUID | None = None
    text_note: str | None = Field(default=None, max_length=4000)
    x: float = 0
    y: float = 0
    width: float = Field(default=220, ge=80, le=1200)
    height: float = Field(default=140, ge=60, le=1200)
    color: str | None = Field(default=None, max_length=32)


class CanvasCardUpdate(BaseModel):
    x: float | None = None
    y: float | None = None
    width: float | None = Field(default=None, ge=80, le=1200)
    height: float | None = Field(default=None, ge=60, le=1200)
    color: str | None = Field(default=None, max_length=32)
    text_note: str | None = Field(default=None, max_length=4000)
