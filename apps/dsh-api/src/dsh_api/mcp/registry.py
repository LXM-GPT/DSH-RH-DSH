"""MCP 工具注册表：REST/OpenAPI 与 MCP 共用同一套服务，scope 与标注集中声明。"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from ..deps import CurrentPrincipal
from ..errors import error
from ..schemas import ObjectCreate, ObjectUpdate, SearchRequest, SpaceCreate
from ..services import agents, identity, objects, retrieval, spaces


@dataclass(frozen=True)
class ToolSpec:
    name: str
    title: str
    description: str
    input_schema: dict[str, Any]
    required_scope: str
    read_only: bool
    destructive: bool
    idempotent: bool
    handler: Callable[[Session, CurrentPrincipal, dict[str, Any]], Any]
    open_world: bool = False


def _parse(model: type[BaseModel], arguments: dict[str, Any]) -> Any:
    try:
        return model.model_validate(arguments)
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        location = ".".join(str(part) for part in first.get("loc", ()))
        message = first.get("msg", "参数不合法")
        suffix = f"（{location}）" if location else ""
        raise error(
            "VALIDATION_FAILED", f"工具参数不合法{suffix}：{message}", "TOOL-ARGUMENTS"
        ) from None


def _uuid(value: Any, field: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError, AttributeError):
        raise error("VALIDATION_FAILED", f"{field} 不是合法 UUID", "TOOL-ARGUMENTS") from None


def _actor_type(session: Session, principal: CurrentPrincipal) -> str:
    return identity.whoami(session, principal.principal_id)["principal_type"]


def _space_list(session: Session, principal: CurrentPrincipal, args: dict[str, Any]) -> Any:
    return {"items": spaces.list_spaces(session, bool(args.get("include_archived", False)))}


def _space_create(session: Session, principal: CurrentPrincipal, args: dict[str, Any]) -> Any:
    payload = _parse(SpaceCreate, args)
    return spaces.create_space(
        session,
        principal.principal_id,
        payload.space_type,
        payload.name,
        payload.description,
        payload.parent_space_id,
    )


def _agent_organize(session: Session, principal: CurrentPrincipal, args: dict[str, Any]) -> Any:
    return agents.organize(session, principal.principal_id, principal.principal_id)


def _memory_search(session: Session, principal: CurrentPrincipal, args: dict[str, Any]) -> Any:
    payload = _parse(SearchRequest, args)
    return retrieval.search(session, principal.principal_id, payload)


def _memory_list(session: Session, principal: CurrentPrincipal, args: dict[str, Any]) -> Any:
    limit = max(1, min(int(args.get("limit", 20)), 100))
    offset = max(0, int(args.get("offset", 0)))
    space_id = _uuid(args["space_id"], "space_id") if args.get("space_id") else None
    items = objects.list_objects(
        session,
        space_id,
        args.get("object_type"),
        args.get("status"),
        limit,
        offset,
        args.get("tag"),
        args.get("pinned"),
    )
    return {"items": items, "limit": limit, "offset": offset}


def _memory_get(session: Session, principal: CurrentPrincipal, args: dict[str, Any]) -> Any:
    return objects.get_object(session, _uuid(args.get("object_id"), "object_id"))


def _memory_create(session: Session, principal: CurrentPrincipal, args: dict[str, Any]) -> Any:
    payload = _parse(ObjectCreate, args)
    return objects.create_object(
        session,
        principal.principal_id,
        _actor_type(session, principal),
        payload,
        args.get("idempotency_key"),
    )


def _memory_append(session: Session, principal: CurrentPrincipal, args: dict[str, Any]) -> Any:
    payload = _parse(
        ObjectUpdate,
        {
            "content": args.get("content"),
            "change_summary": args.get("change_summary"),
            "tags": args.get("tags"),
            "title": args.get("title"),
        },
    )
    return objects.append_version(
        session,
        principal.principal_id,
        _actor_type(session, principal),
        _uuid(args.get("object_id"), "object_id"),
        payload,
        args.get("idempotency_key"),
    )


def _memory_relations(session: Session, principal: CurrentPrincipal, args: dict[str, Any]) -> Any:
    return {"items": objects.list_relations(session, _uuid(args.get("object_id"), "object_id"))}


def _memory_provenance(session: Session, principal: CurrentPrincipal, args: dict[str, Any]) -> Any:
    return {"items": objects.list_provenance(session, _uuid(args.get("object_id"), "object_id"))}


TOOLS: list[ToolSpec] = [
    ToolSpec(
        name="space_list",
        title="列出记忆空间",
        description="列出当前主体可访问的记忆空间（含自己创建的空间）",
        input_schema={
            "type": "object",
            "properties": {"include_archived": {"type": "boolean", "default": False}},
        },
        required_scope="memory:read",
        read_only=True,
        destructive=False,
        idempotent=True,
        handler=_space_list,
    ),
    ToolSpec(
        name="space_create",
        title="创建记忆空间",
        description="创建一个归当前主体所有的记忆空间；首次接入授权后无需人类再次审批",
        input_schema={
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "space_type": {
                    "type": "string",
                    "enum": ["PRIVATE", "SHARED", "PROJECT", "ORGANIZATION"],
                    "default": "PRIVATE",
                },
                "description": {"type": "string"},
                "parent_space_id": {"type": "string"},
            },
            "required": ["name"],
        },
        required_scope="memory:write",
        read_only=False,
        destructive=False,
        idempotent=False,
        handler=_space_create,
    ),
    ToolSpec(
        name="agent_organize",
        title="整理 Agent 记忆",
        description="触发 Agent 自主记忆整理：去重、过期扫描、每日覆盖与检索投影",
        input_schema={"type": "object", "properties": {}},
        required_scope="memory:write",
        read_only=False,
        destructive=False,
        idempotent=True,
        handler=_agent_organize,
    ),
    ToolSpec(
        name="memory_search",
        title="检索记忆",
        description="在可访问的记忆空间中做混合检索（向量 + 全文），返回摘要与来源",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "space_id": {"type": "string"},
                "mode": {
                    "type": "string",
                    "enum": ["HYBRID", "KEYWORD", "VECTOR"],
                    "default": "HYBRID",
                },
                "limit": {"type": "integer", "default": 5},
            },
            "required": ["query"],
        },
        required_scope="memory:read",
        read_only=True,
        destructive=False,
        idempotent=True,
        handler=_memory_search,
    ),
    ToolSpec(
        name="memory_list",
        title="列出记忆",
        description="按空间/类型/标签/状态分页列出可访问的记忆对象",
        input_schema={
            "type": "object",
            "properties": {
                "space_id": {"type": "string"},
                "object_type": {"type": "string"},
                "status": {"type": "string"},
                "tag": {"type": "string"},
                "pinned": {"type": "boolean"},
                "limit": {"type": "integer", "default": 20, "minimum": 1, "maximum": 100},
                "offset": {"type": "integer", "default": 0, "minimum": 0},
            },
        },
        required_scope="memory:read",
        read_only=True,
        destructive=False,
        idempotent=True,
        handler=_memory_list,
    ),
    ToolSpec(
        name="memory_get",
        title="读取记忆",
        description="按 ID 读取一条记忆对象及其当前版本",
        input_schema={
            "type": "object",
            "properties": {"object_id": {"type": "string"}},
            "required": ["object_id"],
        },
        required_scope="memory:read",
        read_only=True,
        destructive=False,
        idempotent=True,
        handler=_memory_get,
    ),
    ToolSpec(
        name="memory_create",
        title="创建记忆",
        description="在指定空间创建记忆对象",
        input_schema={
            "type": "object",
            "properties": {
                "space_id": {"type": "string"},
                "object_type": {"type": "string"},
                "title": {"type": "string"},
                "content": {"type": "object"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "change_summary": {"type": "string"},
                "idempotency_key": {"type": "string"},
            },
            "required": ["space_id", "title", "content"],
        },
        required_scope="memory:write",
        read_only=False,
        destructive=False,
        idempotent=False,
        handler=_memory_create,
    ),
    ToolSpec(
        name="memory_append",
        title="追加记忆版本",
        description="为已有记忆对象追加新版本（内容/标签/标题可更新）",
        input_schema={
            "type": "object",
            "properties": {
                "object_id": {"type": "string"},
                "content": {"type": "object"},
                "change_summary": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "title": {"type": "string"},
                "idempotency_key": {"type": "string"},
            },
            "required": ["object_id", "content"],
        },
        required_scope="memory:write",
        read_only=False,
        destructive=False,
        idempotent=False,
        handler=_memory_append,
    ),
    ToolSpec(
        name="memory_relations",
        title="查询记忆关系",
        description="查询一条记忆对象的关系列表",
        input_schema={
            "type": "object",
            "properties": {"object_id": {"type": "string"}},
            "required": ["object_id"],
        },
        required_scope="memory:read",
        read_only=True,
        destructive=False,
        idempotent=True,
        handler=_memory_relations,
    ),
    ToolSpec(
        name="memory_provenance",
        title="查询记忆来源",
        description="查询记忆对象的来源链",
        input_schema={
            "type": "object",
            "properties": {"object_id": {"type": "string"}},
            "required": ["object_id"],
        },
        required_scope="memory:read",
        read_only=True,
        destructive=False,
        idempotent=True,
        handler=_memory_provenance,
    ),
]

TOOLS_BY_NAME = {tool.name: tool for tool in TOOLS}


def list_tools(principal: CurrentPrincipal) -> list[dict[str, Any]]:
    """只返回当前令牌有权调用的工具，减少客户端 prompt 占用并避免误导。"""
    result: list[dict[str, Any]] = []
    for tool in TOOLS:
        if tool.required_scope not in principal.scopes:
            continue
        result.append(
            {
                "name": tool.name,
                "description": tool.description,
                "inputSchema": tool.input_schema,
                "annotations": {
                    "title": tool.title,
                    "readOnlyHint": tool.read_only,
                    "destructiveHint": tool.destructive,
                    "idempotentHint": tool.idempotent,
                    "openWorldHint": tool.open_world,
                },
            }
        )
    return result


def find_tool(name: str) -> ToolSpec | None:
    return TOOLS_BY_NAME.get(name)
