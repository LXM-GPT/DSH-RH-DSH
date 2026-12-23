"""路由级作用域策略：声明式映射，REST 与 MCP 共用同一套 scope 语义。

作用域本身是数据（`principals.scopes` / `api_tokens.scopes`），这里只声明
“某个接口/工具至少需要哪个作用域”。未登记的业务路由默认拒绝（fail closed），
避免新增接口忘记声明权限。
"""

from __future__ import annotations

from fastapi import Request

from .deps import require_scope, resolve_principal
from .errors import error

PUBLIC_ROUTES = frozenset(
    {
        "auth:register",
        "auth:login",
        "auth:refresh",
    }
)

# key = "<api module>:<endpoint function>"；value = None 表示只需已认证
ROUTE_SCOPES: dict[str, str | None] = {
    # ---- 身份与令牌 ----
    "auth:revoke": None,
    "auth:whoami": None,
    "auth:list_principals": "memory:read",
    "auth:create_agent_principal": "memory:admin",
    "auth:get_principal": "memory:read",
    "auth:update_principal": "memory:admin",
    "auth:rotate_credential": "memory:admin",
    "auth:create_token": None,
    "auth:list_tokens": None,
    "auth:revoke_token": None,
    # ---- 空间 ----
    "spaces:list_spaces": "memory:read",
    "spaces:create_space": "memory:write",
    "spaces:space_tree": "memory:read",
    "spaces:get_space": "memory:read",
    "spaces:update_space": "memory:write",
    "spaces:archive_space": "memory:write",
    "spaces:migrate_space": "memory:write",
    "spaces:delete_space": "memory:write",
    "spaces:list_members": "memory:read",
    "spaces:add_member": "memory:write",
    "spaces:remove_member": "memory:write",
    # ---- 记忆对象与派生能力 ----
    "memory:list_objects": "memory:read",
    "memory:list_tags": "memory:read",
    "memory:list_pins": "memory:read",
    "memory:pin_object": "memory:write",
    "memory:unpin_object": "memory:write",
    "memory:create_object": "memory:write",
    "memory:get_object": "memory:read",
    "memory:update_object": "memory:write",
    "memory:archive_object": "memory:write",
    "memory:restore_object": "memory:write",
    "memory:transfer_object": "memory:write",
    "memory:list_versions": "memory:read",
    "memory:diff_versions": "memory:read",
    "memory:rollback_object": "memory:write",
    "memory:get_version": "memory:read",
    "memory:list_snapshots": "memory:read",
    "memory:create_snapshot": "memory:write",
    "memory:restore_snapshot": "memory:write",
    "memory:publish_object": "memory:write",
    "memory:list_relations": "memory:read",
    "memory:create_relation": "memory:write",
    "memory:remove_relation": "memory:write",
    "memory:list_provenance": "memory:read",
    "memory:add_provenance": "memory:write",
    "memory:enrich_object": "memory:write",
    "memory:detect_duplicates": "memory:read",
    "memory:upload_asset": "memory:write",
    "memory:download_asset": "memory:read",
    "memory:create_transformation_run": "memory:write",
    "memory:list_transformation_runs": "memory:read",
    "memory:presign_asset": "memory:write",
    "memory:register_asset": "memory:write",
    "memory:list_assets": "memory:read",
    "memory:set_agent_binding": "memory:write",
    "memory:get_agent_binding": "memory:read",
    "memory:propose_change": "memory:write",
    "memory:list_object_proposals": "memory:read",
    "memory:decide_proposal": "memory:write",
    "memory:export_memory": "memory:read",
    "memory:import_memory": "memory:write",
    # ---- 权限 ----
    "permissions:list_grants": "memory:read",
    "permissions:create_grant": "memory:write",
    "permissions:revoke_grant": "memory:write",
    "permissions:create_decision": "memory:read",
    "permissions:create_delivery": "memory:read",
    "permissions:create_egress_authorization": "memory:write",
    "permissions:create_egress_decision": "memory:read",
    # ---- 检索 ----
    "retrieval:project_document": "memory:write",
    "retrieval:rebuild_space": "memory:write",
    "retrieval:embedding_status": "memory:read",
    "retrieval:search": "memory:read",
    "retrieval:ask": "memory:read",
    # ---- 图谱 / 时间流 / 画布 / 集合 / Agent ----
    "graph:get_graph": "memory:read",
    "graph:get_backlinks": "memory:read",
    "timeline:get_timeline": "memory:read",
    "timeline:get_daily_note": "memory:read",
    "timeline:ensure_daily_note": "memory:write",
    "canvas:list_boards": "memory:read",
    "canvas:create_board": "memory:write",
    "canvas:get_board": "memory:read",
    "canvas:delete_board": "memory:write",
    "canvas:add_card": "memory:write",
    "canvas:update_card": "memory:write",
    "canvas:delete_card": "memory:write",
    "agents:list_my_agents": "memory:read",
    "agents:organize_my_memories": "memory:write",
    "agents:claim_agent": "memory:write",
    "agents:agent_observatory": "memory:read",
    "agents:agent_memory_map": "memory:read",
    "agents:agent_memory_card": "memory:read",
    "collections:list_collections": "memory:read",
    "collections:create_collection": "memory:write",
    "collections:delete_collection": "memory:write",
    "collections:list_collection_items": "memory:read",
    "collections:add_collection_item": "memory:write",
    "collections:remove_collection_item": "memory:write",
    # ---- Webhook / Outbox ----
    "webhooks:list_subscriptions": "memory:read",
    "webhooks:create_subscription": "memory:write",
    "webhooks:delete_subscription": "memory:write",
    "webhooks:dispatch_outbox": "memory:admin",
    "webhooks:list_deliveries": "memory:read",
    "webhooks:list_outbox": "memory:admin",
    # ---- 删除 ----
    "deletion:create_deletion": "memory:write",
    "deletion:get_deletion": "memory:read",
    "deletion:plan_deletion": "memory:write",
    "deletion:execute_deletion": "memory:write",
    "deletion:verify_deletion": "memory:write",
    # ---- 审计与维护 ----
    "audit:list_events": "audit:read",
    "audit:audit_integrity": "audit:read",
    "audit:maintenance_report": "audit:read",
    "audit:maintenance_metrics": "audit:read",
    "audit:lifecycle_stats": "memory:read",
    "audit:lifecycle_run": "memory:write",
}


def route_key(request: Request) -> str | None:
    route = request.scope.get("route")
    endpoint = getattr(route, "endpoint", None)
    if endpoint is None:
        return None
    module = endpoint.__module__.rsplit(".", 1)[-1]
    return f"{module}:{endpoint.__name__}"


def authorize_request(request: Request) -> None:
    """作为 router 级依赖执行：先认证，再按声明的作用域放行。"""
    key = route_key(request)
    if key is None or key in PUBLIC_ROUTES:
        return
    if key not in ROUTE_SCOPES:
        raise error("NOT_AUTHORIZED", "路由未配置访问作用域", "SCOPE-UNCONFIGURED")
    principal = getattr(request.state, "principal", None)
    if principal is None:
        principal = resolve_principal(request.headers.get("authorization"))
        request.state.principal = principal
    required = ROUTE_SCOPES[key]
    if required is not None:
        require_scope(principal, required)
