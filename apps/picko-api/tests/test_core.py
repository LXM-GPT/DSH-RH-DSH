"""Picko 验收用例：账户、Provider、Agent、项目、任务、编排、治理、工具、成果、监控、DSH 集成。"""

from __future__ import annotations

import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

from picko_api.services import inference

from .conftest import (
    create_agent,
    create_project,
    create_task,
    headers_of,
    register,
)


def test_health(client: TestClient) -> None:
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/ready").json()["status"] == "ready"


def test_register_login_refresh(client: TestClient) -> None:
    registered = register(client, "alice")
    email = registered["user"]["email"]

    login = client.post("/v1/auth/login", json={"identifier": email, "password": "Passw0rd!123"})
    assert login.status_code == 200, login.text
    tokens = login.json()["tokens"]

    whoami = client.get("/v1/auth/whoami", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert whoami.status_code == 200
    assert whoami.json()["email"] == email

    refreshed = client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200
    reused = client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert reused.status_code == 401


def test_same_named_agents_are_isolated_between_users(client: TestClient) -> None:
    tenant_one = register(client, f"tenant-a-{uuid.uuid4().hex[:8]}")
    tenant_two = register(client, f"tenant-b-{uuid.uuid4().hex[:8]}")
    headers_one = headers_of(tenant_one)
    headers_two = headers_of(tenant_two)

    provider_one = client.post(
        "/v1/providers",
        json={
            "name": "vLLM A",
            "kind": "MODEL_API",
            "adapter": "vllm",
            "base_url": "http://localhost:8000/v1",
            "api_key": "key-tenant-a",
        },
        headers=headers_one,
    )
    provider_two = client.post(
        "/v1/providers",
        json={
            "name": "vLLM B",
            "kind": "MODEL_API",
            "adapter": "vllm",
            "base_url": "http://localhost:8000/v1",
            "api_key": "key-tenant-b",
        },
        headers=headers_two,
    )
    assert provider_one.status_code == 201 and provider_two.status_code == 201

    agent_one = client.post(
        "/v1/agents",
        json={
            "name": "gpt",
            "provider_id": provider_one.json()["provider_id"],
            "model_name": "Qwen/Qwen3-8B",
            "endpoint_kind": "MODEL_API",
            "capability_tags": ["chat"],
        },
        headers=headers_one,
    )
    agent_two = client.post(
        "/v1/agents",
        json={
            "name": "gpt",
            "provider_id": provider_two.json()["provider_id"],
            "model_name": "deepseek-chat",
            "endpoint_kind": "MODEL_API",
            "capability_tags": ["chat"],
        },
        headers=headers_two,
    )
    assert agent_one.status_code == 201 and agent_two.status_code == 201
    assert agent_one.json()["agent_id"] != agent_two.json()["agent_id"]

    list_one = client.get("/v1/agents", headers=headers_one).json()["items"]
    list_two = client.get("/v1/agents", headers=headers_two).json()["items"]
    assert [item["agent_id"] for item in list_one] == [agent_one.json()["agent_id"]]
    assert [item["agent_id"] for item in list_two] == [agent_two.json()["agent_id"]]

    cross_update = client.patch(
        f"/v1/agents/{agent_two.json()['agent_id']}",
        json={"name": "gpt-hijacked"},
        headers=headers_one,
    )
    assert cross_update.status_code == 404, "同名 Agent 属于不同用户，跨用户操作必须不可见"


def test_provider_agent_and_endpoint(client: TestClient) -> None:
    owner = register(client, "owner")
    headers = headers_of(owner)

    provider = client.post(
        "/v1/providers",
        json={
            "name": "本地 vLLM",
            "kind": "MODEL_API",
            "adapter": "vllm",
            "base_url": "http://localhost:8000/v1",
            "api_key": "secret-key",
            "capabilities": ["chat", "embedding"],
        },
        headers=headers,
    )
    assert provider.status_code == 201, provider.text
    assert provider.json()["has_credential"] is True

    verified = client.post(f"/v1/providers/{provider.json()['provider_id']}/verify", headers=headers)
    assert verified.status_code == 200
    assert verified.json()["status"] == "VERIFIED"

    agent = client.post(
        "/v1/agents",
        json={
            "name": "编码 Agent",
            "provider_id": provider.json()["provider_id"],
            "model_name": "qwen3-vl:8b",
            "endpoint_kind": "MODEL_API",
            "capability_tags": ["coding", "review"],
            "capabilities": ["write_code"],
        },
        headers=headers,
    )
    assert agent.status_code == 201, agent.text

    endpoint = client.post(
        f"/v1/agents/{agent.json()['agent_id']}/endpoints",
        json={"kind": "MODEL_API", "address": "http://localhost:8000/v1", "auth_mode": "NONE"},
        headers=headers,
    )
    assert endpoint.status_code == 201

    listed = client.get("/v1/agents", headers=headers).json()["items"]
    assert listed[0]["capabilities"] == ["write_code"]


def test_project_task_transitions_and_dependency(client: TestClient) -> None:
    owner = register(client, "owner")
    headers = headers_of(owner)
    leader = create_agent(client, headers, "leader", ["planning"])
    project = create_project(client, headers, leader["agent_id"])

    first = create_task(client, headers, project["project_id"], "设计")
    second = create_task(client, headers, project["project_id"], "实现", depends_on=[first["task_id"]])

    invalid = client.patch(f"/v1/tasks/{second['task_id']}", json={"status": "DONE"}, headers=headers)
    assert invalid.status_code == 409

    for status in ("READY", "IN_PROGRESS", "REVIEW", "DONE"):
        response = client.patch(f"/v1/tasks/{first['task_id']}", json={"status": status}, headers=headers)
        assert response.status_code == 200, response.text

    progressed = client.patch(
        f"/v1/tasks/{second['task_id']}", json={"status": "READY"}, headers=headers
    )
    assert progressed.status_code == 200, progressed.text
    progressed = client.patch(
        f"/v1/tasks/{second['task_id']}", json={"status": "IN_PROGRESS"}, headers=headers
    )
    assert progressed.status_code == 200, progressed.text

    events = client.get(f"/v1/tasks/{second['task_id']}/events", headers=headers).json()["items"]
    assert events


def test_orchestration_plan_and_dispatch(client: TestClient) -> None:
    owner = register(client, "owner")
    headers = headers_of(owner)
    leader = create_agent(client, headers, "leader", ["planning"])
    worker = create_agent(client, headers, "worker", ["coding"])
    project = create_project(client, headers, leader["agent_id"])
    client.post(
        f"/v1/projects/{project['project_id']}/members",
        json={"member_kind": "AGENT", "member_id": worker["agent_id"], "role": "MEMBER"},
        headers=headers,
    )

    task_a = create_task(client, headers, project["project_id"], "任务A", priority=5)
    task_b = create_task(client, headers, project["project_id"], "任务B", depends_on=[task_a["task_id"]])
    client.patch(f"/v1/tasks/{task_a['task_id']}", json={"status": "READY"}, headers=headers)
    client.patch(f"/v1/tasks/{task_b['task_id']}", json={"status": "READY"}, headers=headers)

    plan = client.post(f"/v1/projects/{project['project_id']}/orchestration/plan", headers=headers)
    assert plan.status_code == 200
    waves = plan.json()["waves"]
    assert len(waves) == 2, waves
    assert waves[0] == [task_a["task_id"]]
    assert waves[1] == [task_b["task_id"]]

    dispatched = client.post(f"/v1/projects/{project['project_id']}/orchestration/dispatch", headers=headers)
    assert dispatched.status_code == 200, dispatched.text
    assignments = dispatched.json()["assignments"]
    assert len(assignments) == 1
    assert assignments[0]["task_id"] == task_a["task_id"]


def test_high_risk_decision_requires_user_approval(client: TestClient) -> None:
    owner = register(client, "owner")
    headers = headers_of(owner)
    leader = create_agent(client, headers, "leader", ["planning"])
    project = create_project(client, headers, leader["agent_id"])

    decision = client.post(
        f"/v1/projects/{project['project_id']}/decisions",
        json={
            "topic": "删除历史成果",
            "proposal": "清理全部旧版本",
            "risk_level": "HIGH",
            "agent_id": leader["agent_id"],
        },
        headers=headers,
    )
    assert decision.status_code == 201, decision.text
    assert decision.json()["status"] == "PENDING_USER"

    approvals = client.get(f"/v1/projects/{project['project_id']}/approvals", headers=headers).json()["items"]
    assert len(approvals) == 1
    approval_id = approvals[0]["approval_id"]

    resolved = client.post(
        f"/v1/approvals/{approval_id}/resolve", json={"approve": True, "reason": "确认执行"}, headers=headers
    )
    assert resolved.status_code == 200

    decisions = client.get(f"/v1/projects/{project['project_id']}/decisions", headers=headers).json()["items"]
    assert decisions[0]["status"] == "APPROVED"


def test_low_risk_decision_is_autonomous(client: TestClient) -> None:
    owner = register(client, "owner")
    headers = headers_of(owner)
    project = create_project(client, headers)
    decision = client.post(
        f"/v1/projects/{project['project_id']}/decisions",
        json={"topic": "调整任务顺序", "proposal": "先做高优先级", "risk_level": "LOW"},
        headers=headers,
    )
    assert decision.json()["status"] == "APPROVED"


def test_tool_runtime_local_execution(client: TestClient) -> None:
    owner = register(client, "owner")
    headers = headers_of(owner)
    agent = create_agent(client, headers, "tool-agent")

    tool = client.post(
        "/v1/tools",
        json={
            "name": "text-stats",
            "kind": "LOCAL",
            "description": "统计文本长度",
            "input_schema": {"text": "string"},
            "config": {"handler": "text.stats"},
        },
        headers=headers,
    )
    assert tool.status_code == 201, tool.text
    tool_id = tool.json()["tool_id"]
    assert tool.json()["config"]["handler"] == "text.stats"

    denied = client.post(
        f"/v1/tools/{tool_id}/invoke",
        json={"agent_id": agent["agent_id"], "arguments": {"text": "DSH"}},
        headers=headers,
    )
    assert denied.status_code == 403

    client.post(
        f"/v1/tools/{tool_id}/grants",
        json={"agent_id": agent["agent_id"], "permissions": ["INVOKE"]},
        headers=headers,
    )
    allowed = client.post(
        f"/v1/tools/{tool_id}/invoke",
        json={"agent_id": agent["agent_id"], "arguments": {"text": "第一行\n第二行"}},
        headers=headers,
    )
    assert allowed.status_code == 200, allowed.text
    payload = allowed.json()
    assert payload["status"] == "SUCCEEDED"
    assert payload["output"]["chars"] == 7
    assert payload["output"]["lines"] == 2
    assert payload["latency_ms"] >= 0
    assert payload["safety_verdict"] == "ALLOWED"

    invocations = client.get(f"/v1/tools/{tool_id}/invocations", headers=headers).json()["items"]
    assert invocations[0]["status"] == "SUCCEEDED"
    assert invocations[-1]["status"] == "DENIED"

    revoked = client.post(
        f"/v1/tools/{tool_id}/revoke",
        json={"agent_id": agent["agent_id"]},
        headers=headers,
    )
    assert revoked.status_code == 200, revoked.text
    blocked = client.post(
        f"/v1/tools/{tool_id}/invoke",
        json={"agent_id": agent["agent_id"], "arguments": {"text": "DSH"}},
        headers=headers,
    )
    assert blocked.status_code == 403


def test_tool_runtime_failure_paths(client: TestClient) -> None:
    owner = register(client, "owner")
    headers = headers_of(owner)
    agent = create_agent(client, headers, "failure-agent")

    http_tool = client.post(
        "/v1/tools",
        json={
            "name": "unreachable-http",
            "kind": "HTTP",
            "description": "不可达上游",
            "config": {"url": "http://127.0.0.1:9/probe", "timeout": 1},
        },
        headers=headers,
    )
    assert http_tool.status_code == 201, http_tool.text
    http_tool_id = http_tool.json()["tool_id"]
    client.post(
        f"/v1/tools/{http_tool_id}/grants",
        json={"agent_id": agent["agent_id"], "permissions": ["INVOKE"]},
        headers=headers,
    )
    failed = client.post(
        f"/v1/tools/{http_tool_id}/invoke",
        json={"agent_id": agent["agent_id"], "arguments": {"ping": True}},
        headers=headers,
    )
    assert failed.status_code == 200, failed.text
    assert failed.json()["status"] == "FAILED"
    assert failed.json()["error_code"] in {"TOOL-UNREACHABLE", "TOOL-TIMEOUT"}

    mcp_tool = client.post(
        "/v1/tools",
        json={"name": "mcp-no-endpoint", "kind": "MCP", "description": "缺少 endpoint"},
        headers=headers,
    )
    mcp_tool_id = mcp_tool.json()["tool_id"]
    client.post(
        f"/v1/tools/{mcp_tool_id}/grants",
        json={"agent_id": agent["agent_id"], "permissions": ["INVOKE"]},
        headers=headers,
    )
    blocked = client.post(
        f"/v1/tools/{mcp_tool_id}/invoke",
        json={"agent_id": agent["agent_id"], "arguments": {}},
        headers=headers,
    )
    assert blocked.status_code == 200
    assert blocked.json()["status"] == "FAILED"
    assert blocked.json()["error_code"] == "TOOL-ENDPOINT-MISSING"
    assert blocked.json()["safety_verdict"] == "BLOCKED"

    tool_log = client.get(f"/v1/tools/{http_tool_id}/invocations", headers=headers).json()["items"]
    assert tool_log[0]["status"] == "FAILED"
    assert tool_log[0]["error_message"]


def test_provider_probe_records_availability(client: TestClient) -> None:
    owner = register(client, "owner")
    headers = headers_of(owner)

    healthy_target = client.post(
        "/v1/providers",
        json={
            "name": "本地探活目标",
            "kind": "MODEL_API",
            "adapter": "vllm",
            "base_url": "http://127.0.0.1:9",
        },
        headers=headers,
    )
    assert healthy_target.status_code == 201, healthy_target.text
    provider_id = healthy_target.json()["provider_id"]

    probed = client.post(f"/v1/providers/{provider_id}/probe", headers=headers)
    assert probed.status_code == 200, probed.text
    assert probed.json()["status"] == "UNHEALTHY"
    assert probed.json()["error"]
    assert probed.json()["latency_ms"] is not None

    listed = client.get("/v1/providers", headers=headers).json()["items"]
    record = next(item for item in listed if item["provider_id"] == provider_id)
    assert record["last_probe_status"] == "UNHEALTHY"
    assert record["last_probe_at"]

    credential_only = client.post(
        "/v1/providers",
        json={"name": "仅凭证", "kind": "MODEL_API", "adapter": "openai", "api_key": "secret"},
        headers=headers,
    )
    credential_id = credential_only.json()["provider_id"]
    probe = client.post(f"/v1/providers/{credential_id}/probe", headers=headers)
    assert probe.status_code == 200
    assert probe.json()["status"] == "CREDENTIAL_OK"


def test_workspace_file_versioning_and_artifact_review(client: TestClient) -> None:
    owner = register(client, "owner")
    headers = headers_of(owner)
    project = create_project(client, headers)

    workspace = client.post(
        f"/v1/projects/{project['project_id']}/workspaces", json={"name": "主工作区"}, headers=headers
    )
    assert workspace.status_code == 201
    workspace_id = workspace.json()["workspace_id"]

    digest = "a" * 64
    first = client.post(
        f"/v1/workspaces/{workspace_id}/files",
        json={"path": "src/main.py", "sha256": digest, "byte_size": 120},
        headers=headers,
    )
    second = client.post(
        f"/v1/workspaces/{workspace_id}/files",
        json={"path": "src/main.py", "sha256": "b" * 64, "byte_size": 150},
        headers=headers,
    )
    assert first.status_code == 201 and second.status_code == 201
    assert second.json()["version"] == 2

    artifact = client.post(
        f"/v1/projects/{project['project_id']}/artifacts",
        json={
            "kind": "CODE",
            "title": "主程序",
            "uri": f"workspace://{workspace_id}/src/main.py",
            "submitted_by_kind": "USER",
            "submitted_by_id": owner["user"]["user_id"],
        },
        headers=headers,
    )
    assert artifact.status_code == 201, artifact.text

    review = client.post(
        f"/v1/artifacts/{artifact.json()['artifact_id']}/reviews",
        json={
            "reviewer_kind": "USER",
            "reviewer_id": owner["user"]["user_id"],
            "verdict": "ACCEPT",
            "comments": "符合验收标准",
        },
        headers=headers,
    )
    assert review.status_code == 201
    assert review.json()["status"] == "ACCEPTED"

    monitor = client.get(f"/v1/projects/{project['project_id']}/monitor", headers=headers).json()
    assert monitor["artifacts"][0]["status"] == "ACCEPTED"


def test_dsh_link_and_memory_push_degrades(client: TestClient) -> None:
    owner = register(client, "owner")
    headers = headers_of(owner)
    agent = create_agent(client, headers, "memory-agent")
    project = create_project(client, headers)

    link = client.post(
        f"/v1/agents/{agent['agent_id']}/dsh-link",
        json={"dsh_principal_id": str(uuid.uuid4()), "dsh_space_id": str(uuid.uuid4())},
        headers=headers,
    )
    assert link.status_code == 201

    pushed = client.post(
        f"/v1/projects/{project['project_id']}/memory/push",
        json={"agent_id": agent["agent_id"], "title": "项目经验", "content": "本次交付使用 DSH 记忆"},
        headers=headers,
    )
    assert pushed.status_code == 200
    payload = pushed.json()
    assert payload["delivered"] is False
    assert payload["reason"] in {"DSH_NOT_CONFIGURED", "DSH_LINK_MISSING"}


def test_project_isolation_between_users(client: TestClient) -> None:
    alice = register(client, "alice")
    bob = register(client, "bob")
    project = create_project(client, headers_of(alice))
    forbidden = client.get(f"/v1/projects/{project['project_id']}", headers=headers_of(bob))
    assert forbidden.status_code == 404


def test_orchestration_run_closes_loop(client: TestClient) -> None:
    registered = register(client, "nora")
    headers = headers_of(registered)
    leader = create_agent(client, headers, name="leader")
    worker = create_agent(client, headers, name="worker")
    project = create_project(client, headers, leader_id=leader["agent_id"])
    for agent, role in ((leader, "LEADER"), (worker, "MEMBER")):
        added = client.post(
            f"/v1/projects/{project['project_id']}/members",
            json={"member_kind": "AGENT", "member_id": agent["agent_id"], "role": role},
            headers=headers,
        )
        assert added.status_code == 201, added.text

    first = create_task(client, headers, project["project_id"], title="前置任务", priority=5)
    second = create_task(client, headers, project["project_id"], title="后续任务", depends_on=[first["task_id"]])
    for task in (first, second):
        patched = client.patch(f"/v1/tasks/{task['task_id']}", json={"status": "READY"}, headers=headers)
        assert patched.status_code == 200, patched.text

    run = client.post(f"/v1/projects/{project['project_id']}/orchestration/run", headers=headers)
    assert run.status_code == 200, run.text
    data = run.json()
    assert data["assigned_total"] == 1
    assert len(data["rounds"]) == 2
    assert data["rounds"][0]["assignments"][0]["task_id"] == first["task_id"]
    assert data["rounds"][1]["stopped"] == "NO_READY_TASK"


def test_provider_invoke_meters_usage_and_enforces_quota(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = register(client, "meter")
    headers = headers_of(user)
    provider = client.post(
        "/v1/providers",
        json={
            "name": "计量用 vLLM",
            "kind": "MODEL_API",
            "adapter": "vllm",
            "base_url": "http://localhost:8000/v1",
            "api_key": "secret-key",
            "capabilities": ["chat"],
        },
        headers=headers,
    ).json()
    provider_id = provider["provider_id"]

    limits = client.patch(
        f"/v1/providers/{provider_id}",
        json={
            "monthly_token_limit": 1000,
            "cost_per_1k_prompt": 0.001,
            "cost_per_1k_completion": 0.002,
            "default_model": "Qwen/Qwen3-8B",
        },
        headers=headers,
    )
    assert limits.status_code == 200, limits.text
    assert limits.json()["default_model"] == "Qwen/Qwen3-8B"

    monkeypatch.setattr(
        inference,
        "chat_completion",
        lambda *args, **kwargs: {
            "content": "验收标准由负责人确认。[1]",
            "usage": {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150},
            "model": "Qwen/Qwen3-8B",
        },
    )

    result = client.post(
        f"/v1/providers/{provider_id}/invoke",
        json={"messages": [{"role": "user", "content": "验收标准是什么？"}]},
        headers=headers,
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["content"].startswith("验收标准")
    assert body["usage"]["total_tokens"] == 150
    assert body["cost_usd"] == pytest.approx(0.00018)
    assert body["month_tokens_used"] == 150

    usage = client.get(f"/v1/providers/{provider_id}/usage", headers=headers).json()
    assert usage["calls"] == 1
    assert usage["success_rate"] == 1.0
    assert usage["total_tokens"] == 150
    assert usage["total_cost_usd"] == pytest.approx(0.00018)

    client.patch(f"/v1/providers/{provider_id}", json={"monthly_token_limit": 100}, headers=headers)
    blocked = client.post(
        f"/v1/providers/{provider_id}/invoke",
        json={"messages": [{"role": "user", "content": "再问一次"}]},
        headers=headers,
    )
    assert blocked.status_code == 429
    assert "PROVIDER-QUOTA" in blocked.text


def test_provider_invoke_failure_is_logged_and_ollama_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = register(client, "failure")
    headers = headers_of(user)
    provider = client.post(
        "/v1/providers",
        json={
            "name": "故障 vLLM",
            "kind": "MODEL_API",
            "adapter": "vllm",
            "base_url": "http://localhost:8000/v1",
            "capabilities": ["chat"],
        },
        headers=headers,
    ).json()
    provider_id = provider["provider_id"]

    def unreachable(*args, **kwargs):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(inference, "chat_completion", unreachable)
    failed = client.post(
        f"/v1/providers/{provider_id}/invoke",
        json={"model": "Qwen/Qwen3-8B", "messages": [{"role": "user", "content": "你好"}]},
        headers=headers,
    )
    assert failed.status_code == 503
    assert "PROVIDER-UPSTREAM" in failed.text

    usage = client.get(f"/v1/providers/{provider_id}/usage", headers=headers).json()
    assert usage["calls"] == 1
    assert usage["failed_calls"] == 1
    assert usage["success_rate"] == 0.0
    assert usage["recent"][0]["status"] == "FAILED"

    # 非 OpenAI 兼容适配器（如 ollama）必须被拒绝
    legacy = client.post(
        "/v1/providers",
        json={
            "name": "旧适配器",
            "kind": "MODEL_API",
            "adapter": "ollama",
            "base_url": "http://localhost:11434",
            "capabilities": ["chat"],
        },
        headers=headers,
    ).json()
    rejected = client.post(
        f"/v1/providers/{legacy['provider_id']}/invoke",
        json={"model": "any", "messages": [{"role": "user", "content": "你好"}]},
        headers=headers,
    )
    assert rejected.status_code == 422
    assert "ADAPTER-NOT-SUPPORTED" in rejected.text


def test_route_invoke_falls_back_to_next_provider(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = register(client, "router")
    headers = headers_of(user)

    def make_provider(name: str, port: int) -> str:
        return client.post(
            "/v1/providers",
            json={
                "name": name,
                "kind": "MODEL_API",
                "adapter": "vllm",
                "base_url": f"http://localhost:{port}/v1",
                "capabilities": ["chat"],
            },
            headers=headers,
        ).json()["provider_id"]

    bad_id = make_provider("坏节点", 9999)
    good_id = make_provider("好节点", 8000)

    def fake_chat(base_url, api_key, model, messages, temperature, max_tokens, timeout=60.0):
        if "9999" in base_url:
            raise httpx.ConnectError("connection refused")
        return {
            "content": "来自好节点的回答",
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            "model": model or "Qwen/Qwen3-8B",
        }

    monkeypatch.setattr(inference, "chat_completion", fake_chat)
    routed = client.post(
        "/v1/inference/chat",
        json={"model": "Qwen/Qwen3-8B", "messages": [{"role": "user", "content": "在吗"}]},
        headers=headers,
    )
    assert routed.status_code == 200, routed.text
    body = routed.json()
    assert body["content"] == "来自好节点的回答"
    assert body["chosen_provider_id"] == good_id
    assert [item["status"] for item in body["attempts"]] == ["FAILED", "SUCCESS"]

    assert client.get(f"/v1/providers/{bad_id}/usage", headers=headers).json()["failed_calls"] == 1
    assert client.get(f"/v1/providers/{good_id}/usage", headers=headers).json()["success_calls"] == 1

    def all_down(base_url, api_key, model, messages, temperature, max_tokens, timeout=60.0):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(inference, "chat_completion", all_down)
    exhausted = client.post(
        "/v1/inference/chat",
        json={
            "provider_ids": [good_id, bad_id],
            "model": "Qwen/Qwen3-8B",
            "messages": [{"role": "user", "content": "再问一次"}],
        },
        headers=headers,
    )
    assert exhausted.status_code == 503
    assert "PROVIDER-ALL-FAILED" in exhausted.text
