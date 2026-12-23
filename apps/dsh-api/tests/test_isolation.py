"""多人类账号 / 多 Agent 隔离：主体目录、审计、组织空间与 Agent 绑定。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from .conftest import auth_headers, create_object, create_space, register, unique_name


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


def test_humans_are_isolated_from_each_other(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_id = alice["principal"]["principal_id"]
    bob_id = bob["principal"]["principal_id"]
    alice_headers = auth_headers(alice)
    bob_headers = auth_headers(bob)
    agent = _create_agent(client, alice_headers, unique_name("alice-agent"))
    agent_id = agent["agent"]["principal_id"]

    # 主体目录：人类只看到自己与名下 Agent
    visible = client.get("/v1/principals", headers=alice_headers).json()["items"]
    visible_ids = {item["principal_id"] for item in visible}
    assert alice_id in visible_ids
    assert agent_id in visible_ids
    assert bob_id not in visible_ids

    assert client.get(f"/v1/principals/{bob_id}", headers=alice_headers).status_code == 404

    # 不能改其他人类账号的显示名 / 口令 / 作用域
    assert client.patch(
        f"/v1/principals/{bob_id}", json={"display_name": "hacked"}, headers=alice_headers
    ).status_code == 403
    assert client.post(
        f"/v1/principals/{bob_id}/credentials",
        json={"password": "NewPassw0rd!1"},
        headers=alice_headers,
    ).status_code == 403
    assert client.patch(
        f"/v1/principals/{bob_id}", json={"scopes": ["memory:read"]}, headers=alice_headers
    ).status_code == 403

    # 不能替其他人类账号签发或撤销令牌
    assert client.post(
        "/v1/tokens",
        json={"principal_id": bob_id, "client_label": "evil", "scopes": ["memory:read"]},
        headers=alice_headers,
    ).status_code == 403
    bob_token = client.post(
        "/v1/tokens",
        json={"client_label": "bob-client", "scopes": ["memory:read"]},
        headers=bob_headers,
    ).json()
    assert client.post(
        f"/v1/tokens/{bob_token['token_id']}/revoke", headers=alice_headers
    ).status_code in (403, 404)

    # 人类可以查看和管理自己名下的 Agent，但不能看别人的 Agent
    assert client.get(f"/v1/principals/{agent_id}", headers=alice_headers).status_code == 200
    assert client.get(f"/v1/principals/{agent_id}", headers=bob_headers).status_code == 404


def test_audit_events_are_isolated_and_query_text_is_not_stored(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_id = alice["principal"]["principal_id"]
    alice_headers = auth_headers(alice)
    bob_headers = auth_headers(bob)
    agent = _create_agent(client, alice_headers, unique_name("auditor"))
    agent_id = agent["agent"]["principal_id"]
    agent_headers = agent["headers"]

    # 人类与名下 Agent 各自产生动作
    space = create_space(client, alice_headers)
    obj = create_object(client, alice_headers, space["space_id"], "敏感检索词")
    agent_space = client.post(
        "/v1/spaces",
        json={"name": "agent 空间", "space_type": "PRIVATE"},
        headers=agent_headers,
    ).json()
    client.post(
        "/v1/objects",
        json={
            "space_id": agent_space["space_id"],
            "object_type": "NOTE",
            "title": "agent 私有记忆",
            "content": {"text": "agent 的私有内容"},
        },
        headers=agent_headers,
    )
    client.post(
        "/v1/retrieval/documents", json={"object_id": obj["object_id"]}, headers=alice_headers
    )
    client.post(
        "/v1/retrieval/search",
        json={"query": "敏感检索词", "mode": "KEYWORD"},
        headers=alice_headers,
    )

    # 其他人类看不到 Alice 及其 Agent 的审计事件
    bob_events = client.get("/v1/audit/events?limit=200", headers=bob_headers).json()["items"]
    assert all(e["actor_principal_id"] not in {alice_id, agent_id} for e in bob_events)

    # Alice 能看到自己与名下 Agent 的审计事件
    alice_events = client.get("/v1/audit/events?limit=200", headers=alice_headers).json()["items"]
    actors = {e["actor_principal_id"] for e in alice_events}
    assert alice_id in actors
    assert agent_id in actors

    # 审计里不再保存检索词 / 提问原文
    searched = [e for e in alice_events if e["event_type"] == "retrieval.searched"]
    assert searched
    payload = searched[0]["payload"]
    assert "query" not in payload
    assert payload["query_hash"]
    assert payload["query_length"] == len("敏感检索词")

    # 审计完整性是全局链摘要，仍可验证
    integrity = client.get("/v1/audit/integrity", headers=bob_headers)
    assert integrity.status_code == 200
    assert integrity.json()["intact"] is True


def test_organization_space_requires_explicit_sharing_between_humans(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_headers = auth_headers(alice)
    bob_headers = auth_headers(bob)
    org = create_space(client, alice_headers, "公司大脑", "ORGANIZATION")
    obj = create_object(client, alice_headers, org["space_id"], "组织知识")

    # 组织空间不再对所有人类隐式可读
    assert client.get(f"/v1/spaces/{org['space_id']}", headers=bob_headers).status_code == 404
    assert client.get(f"/v1/objects/{obj['object_id']}", headers=bob_headers).status_code == 404
    bob_spaces = client.get("/v1/spaces", headers=bob_headers).json()["items"]
    assert org["space_id"] not in {item["space_id"] for item in bob_spaces}

    # 显式授权后可读
    grant = client.post(
        "/v1/grants",
        json={
            "resource_kind": "SPACE",
            "resource_id": org["space_id"],
            "grantee_principal_id": bob["principal"]["principal_id"],
            "permissions": ["READ"],
        },
        headers=alice_headers,
    )
    assert grant.status_code == 201, grant.text
    assert client.get(f"/v1/spaces/{org['space_id']}", headers=bob_headers).status_code == 200
    assert client.get(f"/v1/objects/{obj['object_id']}", headers=bob_headers).status_code == 200


def test_agent_binding_requires_ownership(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_headers = auth_headers(alice)
    bob_headers = auth_headers(bob)
    agent = _create_agent(client, alice_headers, unique_name("bound-agent"))
    agent_id = agent["agent"]["principal_id"]

    assert client.put(
        f"/v1/agents/{agent_id}/bindings",
        json={"runtime_kind": "test-runtime"},
        headers=bob_headers,
    ).status_code == 403
    assert client.get(f"/v1/agents/{agent_id}/bindings", headers=bob_headers).status_code == 404

    updated = client.put(
        f"/v1/agents/{agent_id}/bindings",
        json={"runtime_kind": "test-runtime", "model_name": "local"},
        headers=alice_headers,
    )
    assert updated.status_code == 200, updated.text
    assert client.get(f"/v1/agents/{agent_id}/bindings", headers=alice_headers).status_code == 200
