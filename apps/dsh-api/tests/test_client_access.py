"""多客户端接入：API Token、scope 强制、MCP 协议、检索过滤与出站安全。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from .conftest import auth_headers, create_object, create_space, register, unique_name


def _token(client: TestClient, headers: dict, scopes: list[str], label: str = "dsh-desktop") -> dict:
    response = client.post(
        "/v1/tokens",
        json={"client_label": label, "scopes": scopes},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_api_token_scopes_are_enforced_and_filter_mcp_tools(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    create_space(client, headers)

    created = _token(client, headers, ["memory:read"])
    pat_headers = {"Authorization": f"Bearer {created['token']}"}

    assert client.get("/v1/spaces", headers=pat_headers).status_code == 200
    denied = client.post(
        "/v1/spaces", json={"name": "不该创建", "space_type": "PRIVATE"}, headers=pat_headers
    )
    assert denied.status_code == 403, denied.text
    assert denied.json()["constraint"] == "SCOPE-MISSING"

    listed = client.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=pat_headers
    )
    names = {tool["name"] for tool in listed.json()["result"]["tools"]}
    assert "memory_search" in names
    assert "memory_create" not in names

    called = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "memory_create", "arguments": {}},
        },
        headers=pat_headers,
    )
    assert called.json()["result"]["isError"] is True

    escalated = client.post(
        "/v1/tokens",
        json={"client_label": "evil", "scopes": ["audit:read"]},
        headers=pat_headers,
    )
    assert escalated.status_code == 403
    assert escalated.json()["constraint"] == "SCOPE-ESCALATION"


def _create_agent(client: TestClient, owner_headers: dict, name: str) -> dict:
    created = client.post(
        "/v1/principals",
        json={"principal_type": "AGENT", "display_name": name, "password": "Passw0rd!123"},
        headers=owner_headers,
    )
    assert created.status_code == 201, created.text
    agent = created.json()
    login = client.post("/v1/auth/login", json={"identifier": name, "password": "Passw0rd!123"})
    assert login.status_code == 200, login.text
    return {
        "agent": agent,
        "headers": {"Authorization": f"Bearer {login.json()['access_token']}"},
    }


def test_api_token_revoke_and_principal_disable_take_effect(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    alice_headers = auth_headers(alice)

    created = _token(client, alice_headers, ["memory:read"])
    pat_headers = {"Authorization": f"Bearer {created['token']}"}
    assert client.get("/v1/auth/whoami", headers=pat_headers).status_code == 200

    revoked = client.post(
        f"/v1/tokens/{created['token_id']}/revoke", headers=alice_headers
    )
    assert revoked.status_code == 200
    assert client.get("/v1/auth/whoami", headers=pat_headers).status_code == 401

    # 停用自己名下的 Agent 后，其已有访问令牌立即失效
    agent = _create_agent(client, alice_headers, unique_name("worker"))
    assert client.get("/v1/auth/whoami", headers=agent["headers"]).status_code == 200
    disabled = client.patch(
        f"/v1/principals/{agent['agent']['principal_id']}",
        json={"status": "DISABLED"},
        headers=alice_headers,
    )
    assert disabled.status_code == 200, disabled.text
    assert client.get("/v1/spaces", headers=agent["headers"]).status_code in (401, 403)


def test_principal_scope_update_takes_effect_immediately(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    alice_headers = auth_headers(alice)
    agent = _create_agent(client, alice_headers, unique_name("scoped"))
    agent_headers = agent["headers"]

    assert client.post(
        "/v1/spaces", json={"name": "初始空间", "space_type": "PRIVATE"}, headers=agent_headers
    ).status_code == 201

    # 人类所有者收窄自己 Agent 的作用域
    patched = client.patch(
        f"/v1/principals/{agent['agent']['principal_id']}",
        json={"scopes": ["memory:read"]},
        headers=alice_headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["scopes"] == ["memory:read"]

    # 已有会话令牌立即受主体当前作用域约束，不需要等 JWT 过期
    denied = client.post(
        "/v1/spaces", json={"name": "不该创建", "space_type": "PRIVATE"}, headers=agent_headers
    )
    assert denied.status_code == 403
    assert denied.json()["constraint"] == "SCOPE-MISSING"
    assert client.get("/v1/spaces", headers=agent_headers).status_code == 200

    escalated = client.post(
        "/v1/tokens",
        json={"client_label": "evil", "scopes": ["memory:write"]},
        headers=agent_headers,
    )
    assert escalated.status_code == 403


def test_mcp_protocol_handshake_and_notifications(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)

    init = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18"},
        },
        headers=headers,
    )
    assert init.status_code == 200
    assert init.json()["result"]["protocolVersion"] == "2025-06-18"

    note = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers=headers,
    )
    assert note.status_code == 202
    assert note.content == b""

    ping = client.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "ping"}, headers=headers
    )
    assert ping.json()["result"] == {}

    unknown = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "no_such_tool", "arguments": {}},
        },
        headers=headers,
    )
    assert unknown.json()["error"]["code"] == -32602


def test_search_space_filter_is_applied_before_truncation(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space_a = create_space(client, headers, "空间 A")
    space_b = create_space(client, headers, "空间 B")

    for index in range(30):
        obj = create_object(client, headers, space_a["space_id"], f"蓝鲸-{index}")
        client.post("/v1/retrieval/documents", json={"object_id": obj["object_id"]}, headers=headers)
    target = create_object(client, headers, space_b["space_id"], "蓝鲸-目标")
    client.post("/v1/retrieval/documents", json={"object_id": target["object_id"]}, headers=headers)

    body = client.post(
        "/v1/retrieval/search",
        json={"query": "蓝鲸", "mode": "KEYWORD", "space_id": space_b["space_id"], "limit": 1},
        headers=headers,
    ).json()
    assert body["items"], body
    assert body["items"][0]["object_id"] == target["object_id"]
    assert all(item["space_id"] == space_b["space_id"] for item in body["items"])


def test_webhook_blocks_private_network_targets(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)
    subscription = client.post(
        "/v1/webhooks",
        json={
            "name": f"私网钩子-{unique_name('hook')}",
            "target_url": "http://127.0.0.1:9/ssrf",
            "event_types": ["memory.object.created"],
        },
        headers=headers,
    )
    assert subscription.status_code == 201, subscription.text

    create_object(client, headers, space["space_id"], "触发私网钩子")
    result = client.post("/v1/webhooks/dispatch", headers=headers).json()
    assert result["failed"] >= 1
    deliveries = client.get("/v1/webhooks/deliveries", headers=headers).json()["items"]
    assert deliveries[0]["status"] == "FAILED"
    assert "内网" in (deliveries[0]["error"] or "") or "本机" in (deliveries[0]["error"] or "")


def _route_keys() -> set[str]:
    from dsh_api.main import app

    keys: set[str] = set()

    def walk(routes) -> None:
        for route in routes:
            if type(route).__name__ == "_IncludedRouter":
                walk(route.original_router.routes)
            elif hasattr(route, "endpoint") and hasattr(route, "methods"):
                endpoint = route.endpoint
                module = endpoint.__module__.rsplit(".", 1)[-1]
                keys.add(f"{module}:{endpoint.__name__}")

    walk(app.routes)
    return keys


def test_every_business_route_declares_scope() -> None:
    from dsh_api.authz import PUBLIC_ROUTES, ROUTE_SCOPES

    prefixes = (
        "auth:",
        "spaces:",
        "memory:",
        "permissions:",
        "retrieval:",
        "graph:",
        "timeline:",
        "canvas:",
        "agents:",
        "collections:",
        "webhooks:",
        "deletion:",
        "audit:",
    )
    keys = {key for key in _route_keys() if key.startswith(prefixes)}
    assert keys <= set(ROUTE_SCOPES) | PUBLIC_ROUTES
    assert set(ROUTE_SCOPES) <= keys
