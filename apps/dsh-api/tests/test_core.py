"""DSH 核心能力验收用例：身份、空间隔离、版本、溯源、权限、检索、删除、审计、MCP。"""

from __future__ import annotations

import base64
import json
import struct
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

from dsh_api import embedding
from dsh_api.errors import AppError
from dsh_api.services import answering, webhooks

from .conftest import auth_headers, create_object, create_space, register, unique_name


def test_health_and_ready(client: TestClient) -> None:
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/ready").json()["status"] == "ready"


def test_register_login_refresh_rotation(client: TestClient) -> None:
    name = unique_name("human")
    registered = register(client, name)
    principal_id = registered["principal"]["principal_id"]

    login = client.post("/v1/auth/login", json={"identifier": name, "password": "Passw0rd!123"})
    assert login.status_code == 200, login.text
    tokens = login.json()

    whoami = client.get("/v1/auth/whoami", headers=auth_headers({"tokens": tokens}))
    assert whoami.status_code == 200
    assert whoami.json()["principal_id"] == principal_id

    refreshed = client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200
    new_tokens = refreshed.json()
    assert new_tokens["access_token"] != tokens["access_token"]

    reused = client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert reused.status_code == 401, "刷新令牌必须一次性轮换"


def test_private_space_isolated_between_principals(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_headers = auth_headers(alice)
    bob_headers = auth_headers(bob)

    space = create_space(client, alice_headers)
    obj = create_object(client, alice_headers, space["space_id"], "Alice 的私人记忆")

    assert client.get(f"/v1/objects/{obj['object_id']}", headers=alice_headers).status_code == 200
    assert client.get(f"/v1/objects/{obj['object_id']}", headers=bob_headers).status_code == 404
    assert client.get("/v1/spaces", headers=bob_headers).json()["items"] == []


def test_grant_delivery_and_revocation_linearization(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_headers = auth_headers(alice)
    bob_headers = auth_headers(bob)
    space = create_space(client, alice_headers)
    obj = create_object(client, alice_headers, space["space_id"])

    grant = client.post(
        "/v1/grants",
        json={
            "resource_kind": "OBJECT",
            "resource_id": obj["object_id"],
            "grantee_principal_id": bob["principal"]["principal_id"],
            "permissions": ["READ"],
        },
        headers=alice_headers,
    )
    assert grant.status_code == 201, grant.text

    decision = client.post(
        "/v1/access/decisions",
        json={"resource_kind": "OBJECT", "resource_id": obj["object_id"], "operation": "READ"},
        headers=bob_headers,
    )
    assert decision.status_code == 201
    assert decision.json()["decision"] == "ALLOW"

    delivery = client.post(
        "/v1/access/deliveries",
        json={"decision_id": decision.json()["decision_id"]},
        headers=bob_headers,
    )
    assert delivery.status_code == 201, delivery.text
    assert delivery.json()["payload_digest"]

    revoke = client.post(
        f"/v1/grants/{grant.json()['grant_id']}/revoke",
        json={"reason": "测试撤销"},
        headers=alice_headers,
    )
    assert revoke.status_code == 200

    blocked = client.post(
        "/v1/access/deliveries",
        json={"decision_id": decision.json()["decision_id"]},
        headers=bob_headers,
    )
    assert blocked.status_code == 403, "撤销后新的交付必须被阻断"


def test_versioning_and_provenance(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)
    obj = create_object(client, headers, space["space_id"])

    updated = client.patch(
        f"/v1/objects/{obj['object_id']}",
        json={"content": {"text": "第二版内容"}, "change_summary": "修正事实"},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["current_version_no"] == 2

    versions = client.get(f"/v1/objects/{obj['object_id']}/versions", headers=headers).json()["items"]
    assert [v["version_no"] for v in versions] == [2, 1]

    provenance = client.get(f"/v1/objects/{obj['object_id']}/provenance", headers=headers).json()["items"]
    assert len(provenance) == 2
    assert provenance[0]["source_type"] == "USER_INPUT"


def test_publish_creates_independent_copy_with_lineage(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    private = create_space(client, headers, "私人空间")
    project = create_space(client, headers, "项目空间", "PROJECT")
    obj = create_object(client, headers, private["space_id"], "待发布记忆")

    published = client.post(
        f"/v1/objects/{obj['object_id']}/publish",
        json={"target_space_id": project["space_id"], "title": "项目记忆"},
        headers=headers,
    )
    assert published.status_code == 201, published.text
    new_id = published.json()["object_id"]
    assert new_id != obj["object_id"]
    assert published.json()["space_id"] == project["space_id"]

    provenance = client.get(f"/v1/objects/{new_id}/provenance", headers=headers).json()["items"]
    assert provenance[0]["source_type"] == "PUBLICATION"
    assert str(obj["object_id"]) in provenance[0]["source_ref"]

    relations = client.get(f"/v1/objects/{new_id}/relations", headers=headers).json()["items"]
    assert relations[0]["relation_type"] == "DERIVED_FROM"

    # 修改私人源不影响已发布记录
    client.patch(
        f"/v1/objects/{obj['object_id']}",
        json={"content": {"text": "源对象已修改"}},
        headers=headers,
    )
    published_after = client.get(f"/v1/objects/{new_id}", headers=headers).json()
    assert "源对象已修改" not in str(published_after["content"])


def test_retrieval_respects_permission_scope(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_headers = auth_headers(alice)
    bob_headers = auth_headers(bob)
    space = create_space(client, alice_headers)
    obj = create_object(client, alice_headers, space["space_id"], "蓝鲸项目")

    projected = client.post(
        "/v1/retrieval/documents", json={"object_id": obj["object_id"]}, headers=alice_headers
    )
    assert projected.status_code == 201, projected.text
    assert projected.json()["segments"] >= 1

    alice_hits = client.post(
        "/v1/retrieval/search", json={"query": "蓝鲸", "mode": "HYBRID"}, headers=alice_headers
    ).json()["items"]
    assert alice_hits and alice_hits[0]["object_id"] == obj["object_id"]

    keyword_hits = client.post(
        "/v1/retrieval/search", json={"query": "蓝鲸", "mode": "KEYWORD"}, headers=alice_headers
    ).json()["items"]
    assert keyword_hits and keyword_hits[0]["object_id"] == obj["object_id"]

    bob_hits = client.post(
        "/v1/retrieval/search", json={"query": "蓝鲸", "mode": "HYBRID"}, headers=bob_headers
    ).json()["items"]
    assert bob_hits == [], "检索必须受 RLS 权限过滤"


def test_deletion_four_phase_flow(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)
    obj = create_object(client, headers, space["space_id"])
    client.post("/v1/retrieval/documents", json={"object_id": obj["object_id"]}, headers=headers)

    created = client.post(
        "/v1/deletions",
        json={"target_kind": "OBJECT", "target_id": obj["object_id"], "reason": "用户要求彻底擦除"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    request_id = created.json()["request_id"]

    planned = client.post(f"/v1/deletions/{request_id}/plan", headers=headers)
    assert planned.status_code == 201
    assert len(planned.json()["items"]) == 5

    executed = client.post(f"/v1/deletions/{request_id}/execute", headers=headers)
    assert executed.status_code == 201, executed.text

    verified = client.post(f"/v1/deletions/{request_id}/verify", headers=headers)
    assert verified.status_code == 200
    assert verified.json()["result"] == "PASS"
    assert verified.json()["evidence"]["segments"] == 0

    detail = client.get(f"/v1/deletions/{request_id}", headers=headers).json()
    assert detail["status"] == "VERIFIED"


def test_egress_requires_separate_authorization(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)
    obj = create_object(client, headers, space["space_id"])

    auth = client.post(
        "/v1/egress/authorizations",
        json={"provider": "vllm", "purpose": "本地摘要"},
        headers=headers,
    )
    assert auth.status_code == 201

    allowed = client.post(
        "/v1/egress/decisions",
        json={"egress_auth_id": auth.json()["egress_auth_id"], "object_id": obj["object_id"]},
        headers=headers,
    )
    assert allowed.status_code == 201
    assert allowed.json()["decision"] == "ALLOW"

    missing = client.post(
        "/v1/egress/decisions",
        json={
            "egress_auth_id": str(uuid.uuid4()),
            "object_id": obj["object_id"],
        },
        headers=headers,
    )
    assert missing.status_code == 404


def test_audit_chain_and_maintenance_report(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)
    create_object(client, headers, space["space_id"])

    integrity = client.get("/v1/audit/integrity", headers=headers).json()
    assert integrity["intact"] is True
    assert integrity["events"] >= 3

    events = client.get("/v1/audit/events", headers=headers).json()["items"]
    assert any(e["event_type"] == "memory_object.created" for e in events)

    report = client.get("/v1/maintenance/report", headers=headers).json()
    assert report["counts"]["active_objects"] == 1


def test_idempotent_create(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)
    key = str(uuid.uuid4())
    payload = {
        "space_id": space["space_id"],
        "object_type": "NOTE",
        "title": "幂等创建",
        "content": {"text": "同一幂等键只应创建一次"},
    }
    first = client.post("/v1/objects", json=payload, headers={**headers, "Idempotency-Key": key})
    second = client.post("/v1/objects", json=payload, headers={**headers, "Idempotency-Key": key})
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()["object_id"] == second.json()["object_id"]

    conflicting = client.post(
        "/v1/objects",
        json={**payload, "title": "不同内容"},
        headers={**headers, "Idempotency-Key": key},
    )
    assert conflicting.status_code == 409


def test_mcp_tool_call(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)
    create_object(client, headers, space["space_id"], "MCP 记忆")

    listed = client.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=headers
    )
    assert listed.status_code == 200
    assert {tool["name"] for tool in listed.json()["result"]["tools"]} >= {"memory_search", "memory_get"}

    called = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "memory_search", "arguments": {"query": "MCP", "limit": 5}},
        },
        headers=headers,
    )
    assert called.status_code == 200
    assert called.json()["result"]["content"][0]["type"] == "text"


def test_mcp_agent_self_creates_space_and_organizes(client: TestClient) -> None:
    human = register(client, unique_name("owner"))
    human_headers = auth_headers(human)
    agent = _create_agent(client, human_headers, unique_name("mcpagent"))
    agent_headers = agent["headers"]
    agent_id = agent["agent"]["principal_id"]

    def call(name: str, arguments: dict) -> dict:
        response = client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            headers=agent_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert "error" not in body, body
        return json.loads(body["result"]["content"][0]["text"])

    tools = client.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=agent_headers
    ).json()["result"]["tools"]
    assert {"space_list", "space_create", "agent_organize"} <= {tool["name"] for tool in tools}

    space = call("space_create", {"name": "MCP 自主空间", "description": "Agent 自建"})
    assert space["owner_principal_id"] == agent_id
    assert call("space_list", {})["items"][0]["space_id"] == space["space_id"]

    created = call(
        "memory_create",
        {
            "space_id": space["space_id"],
            "object_type": "NOTE",
            "title": "MCP 自主记忆",
            "content": {"text": "通过 MCP 写入，无需人类再次审批。"},
        },
    )
    assert created["object_id"]
    assert client.get(f"/v1/spaces/{space['space_id']}", headers=human_headers).status_code == 404

    job = call("agent_organize", {})
    assert job["status"] == "COMPLETED"
    assert job["summary"]["objects"] == 1

    observatory = client.get(f"/v1/agents/{agent_id}/observatory", headers=human_headers).json()
    assert observatory["object_count"] == 1
    assert observatory["space_count"] == 1


def test_object_tags_and_tag_filter(client: TestClient) -> None:
    tokens = register(client, unique_name("tagger"))
    headers = auth_headers(tokens)
    space = create_space(client, headers)
    tagged = client.post(
        "/v1/objects",
        json={
            "space_id": space["space_id"],
            "object_type": "KNOWLEDGE",
            "title": "带标签的记忆",
            "content": {"text": "标签用于检索过滤"},
            "tags": ["验收", "蓝鲸"],
        },
        headers=headers,
    )
    assert tagged.status_code == 201, tagged.text
    create_object(client, headers, space["space_id"], title="无标签记忆")

    filtered = client.get("/v1/objects?tag=蓝鲸", headers=headers)
    assert filtered.status_code == 200
    titles = [item["title"] for item in filtered.json()["items"]]
    assert titles == ["带标签的记忆"]
    assert filtered.json()["items"][0]["tags"] == ["验收", "蓝鲸"]


def test_version_diff_rollback_and_snapshot(client: TestClient) -> None:
    tokens = register(client, unique_name("evolver"))
    headers = auth_headers(tokens)
    space = create_space(client, headers)
    obj = client.post(
        "/v1/objects",
        json={"space_id": space["space_id"], "object_type": "NOTE", "title": "演化对象",
              "content": {"text": "第一行\n第二行"}},
        headers=headers,
    ).json()
    object_id = obj["object_id"]

    client.patch(
        f"/v1/objects/{object_id}",
        json={"content": {"text": "第一行\n第二行已改\n第三行"}, "change_summary": "追加内容"},
        headers=headers,
    )

    diff = client.get(f"/v1/objects/{object_id}/versions/diff?from_version=1&to_version=2", headers=headers)
    assert diff.status_code == 200, diff.text
    body = diff.json()
    assert body["changed"] is True
    assert body["added_lines"] >= 1
    assert "+第三行" in body["diff"]

    snapshot = client.post(f"/v1/objects/{object_id}/snapshots", json={"label": "验收快照"}, headers=headers)
    assert snapshot.status_code == 201, snapshot.text
    snapshot_id = snapshot.json()["snapshot_id"]
    assert snapshot.json()["version_no"] == 2

    rolled = client.post(f"/v1/objects/{object_id}/rollback", json={"version_no": 1}, headers=headers)
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["current_version_no"] == 3
    assert "第三行" not in rolled.json()["content_text"]

    restored = client.post(f"/v1/snapshots/{snapshot_id}/restore", headers=headers)
    assert restored.status_code == 200, restored.text
    assert restored.json()["current_version_no"] == 4
    assert "第三行" in restored.json()["content_text"]

    versions = client.get(f"/v1/objects/{object_id}/versions", headers=headers).json()["items"]
    assert [v["version_no"] for v in versions] == [4, 3, 2, 1]

    snapshots = client.get(f"/v1/objects/{object_id}/snapshots", headers=headers).json()["items"]
    assert len(snapshots) == 1


def test_lifecycle_expire_and_restore(client: TestClient) -> None:
    tokens = register(client, unique_name("keeper"))
    headers = auth_headers(tokens)
    space = create_space(client, headers)
    created = client.post(
        "/v1/objects",
        json={
            "space_id": space["space_id"],
            "object_type": "EVENT",
            "title": "会过期的记忆",
            "content": {"text": "临时内容"},
            "expires_at": "2020-01-01T00:00:00Z",
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    object_id = created.json()["object_id"]

    stats = client.get("/v1/maintenance/lifecycle", headers=headers)
    assert stats.status_code == 200
    assert stats.json()["expiring_in_7_days"] >= 1

    run = client.post("/v1/maintenance/lifecycle/run", headers=headers)
    assert run.status_code == 200, run.text
    assert run.json()["expired"] == 1
    assert client.get(f"/v1/objects/{object_id}", headers=headers).json()["status"] == "ARCHIVED"

    restored = client.post(f"/v1/objects/{object_id}/restore", headers=headers)
    assert restored.status_code == 200, restored.text
    assert restored.json()["status"] == "ACTIVE"


def test_transfer_ownership_requires_owner(client: TestClient) -> None:
    owner = register(client, unique_name("owner"))
    successor = register(client, unique_name("successor"))
    outsider = register(client, unique_name("outsider"))
    owner_headers = auth_headers(owner)
    successor_headers = auth_headers(successor)
    outsider_headers = auth_headers(outsider)

    space = create_space(client, owner_headers)
    obj = create_object(client, owner_headers, space["space_id"], title="待转移记忆")

    denied = client.post(
        f"/v1/objects/{obj['object_id']}/transfer",
        json={"new_owner_principal_id": successor["principal"]["principal_id"]},
        headers=outsider_headers,
    )
    # RLS 先过滤不可见对象，非相关主体不会得到 403 而是 404，避免泄露对象存在性
    assert denied.status_code == 404, denied.text

    transferred = client.post(
        f"/v1/objects/{obj['object_id']}/transfer",
        json={"new_owner_principal_id": successor["principal"]["principal_id"], "reason": "交接"},
        headers=owner_headers,
    )
    assert transferred.status_code == 200, transferred.text
    assert transferred.json()["owner_principal_id"] == successor["principal"]["principal_id"]

    visible = client.get(f"/v1/objects/{obj['object_id']}", headers=successor_headers)
    assert visible.status_code == 200, visible.text
    assert visible.json()["owner_principal_id"] == successor["principal"]["principal_id"]


def test_enrich_and_duplicates(client: TestClient) -> None:
    tokens = register(client, unique_name("enricher"))
    headers = auth_headers(tokens)
    space = create_space(client, headers)
    body = {"text": "蓝鲸项目 验收 标准：检索 p95 小于 100ms。删除验证需要 PASS。审计链必须完整。"}

    first = client.post(
        "/v1/objects",
        json={"space_id": space["space_id"], "object_type": "KNOWLEDGE", "title": "整理样本", "content": body},
        headers=headers,
    )
    assert first.status_code == 201, first.text
    object_id = first.json()["object_id"]

    enriched = client.post(f"/v1/objects/{object_id}/enrich", headers=headers)
    assert enriched.status_code == 200, enriched.text
    payload = enriched.json()
    assert payload["added_tags"]
    assert payload["summary"]
    assert len(payload["runs"]) == 2

    runs = client.get(f"/v1/objects/{object_id}/transformation-runs", headers=headers).json()["items"]
    assert {run["run_type"] for run in runs} >= {"TAG", "SUMMARIZE"}

    second = client.post(
        "/v1/objects",
        json={"space_id": space["space_id"], "object_type": "KNOWLEDGE", "title": "重复样本", "content": body},
        headers=headers,
    )
    assert second.status_code == 201, second.text
    duplicates = client.get(f"/v1/objects/{object_id}/duplicates", headers=headers)
    assert duplicates.status_code == 200, duplicates.text
    assert [item["object_id"] for item in duplicates.json()["items"]] == [second.json()["object_id"]]


def test_asset_upload_and_download(client: TestClient) -> None:
    tokens = register(client, unique_name("uploader"))
    headers = auth_headers(tokens)
    space = create_space(client, headers)
    obj = create_object(client, headers, space["space_id"], title="附件宿主")

    raw = "DSH-RH 多模态附件内容".encode()
    uploaded = client.post(
        f"/v1/objects/{obj['object_id']}/assets/upload",
        json={
            "filename": "note.txt",
            "mime_type": "text/plain",
            "content_base64": base64.b64encode(raw).decode(),
        },
        headers=headers,
    )
    assert uploaded.status_code == 201, uploaded.text
    asset = uploaded.json()
    assert asset["byte_size"] == len(raw)
    assert asset["sha256"]

    downloaded = client.get(f"/v1/assets/{asset['asset_id']}/download", headers=headers)
    assert downloaded.status_code == 200, downloaded.text
    assert downloaded.content == raw

    listing = client.get(f"/v1/objects/{obj['object_id']}/assets", headers=headers).json()["items"]
    assert len(listing) == 1 and listing[0]["asset_id"] == asset["asset_id"]


def _wav_bytes(sample_rate: int = 8000, seconds: float = 1.0) -> bytes:
    data = b"\x00\x00" * int(sample_rate * seconds)
    header = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE"
    header += b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, sample_rate * 2, 2, 16)
    header += b"data" + struct.pack("<I", len(data))
    return header + data


def _png_bytes(width: int = 8, height: int = 4) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\x00\x00\x00\x00"


def test_asset_metadata_probe(client: TestClient) -> None:
    tokens = register(client, unique_name("prober"))
    headers = auth_headers(tokens)
    space = create_space(client, headers)
    obj = create_object(client, headers, space["space_id"], title="多模态宿主")

    audio = client.post(
        f"/v1/objects/{obj['object_id']}/assets/upload",
        json={
            "filename": "clip.wav",
            "mime_type": "audio/wav",
            "content_base64": base64.b64encode(_wav_bytes()).decode(),
        },
        headers=headers,
    )
    assert audio.status_code == 201, audio.text
    audio_asset = audio.json()
    assert audio_asset["media_kind"] == "AUDIO"
    assert audio_asset["filename"] == "clip.wav"
    assert audio_asset["metadata"]["sample_rate_hz"] == 8000
    assert audio_asset["metadata"]["channels"] == 1
    assert abs(audio_asset["metadata"]["duration_seconds"] - 1.0) < 0.05

    image = client.post(
        f"/v1/objects/{obj['object_id']}/assets/upload",
        json={
            "filename": "cover.png",
            "mime_type": "image/png",
            "content_base64": base64.b64encode(_png_bytes(32, 16)).decode(),
        },
        headers=headers,
    )
    assert image.status_code == 201, image.text
    assert image.json()["media_kind"] == "IMAGE"
    assert image.json()["metadata"]["width"] == 32
    assert image.json()["metadata"]["height"] == 16

    text = client.post(
        f"/v1/objects/{obj['object_id']}/assets/upload",
        json={
            "filename": "notes.md",
            "mime_type": "text/markdown",
            "content_base64": base64.b64encode("第一行\n第二行".encode()).decode(),
        },
        headers=headers,
    )
    assert text.json()["media_kind"] == "TEXT"
    assert text.json()["metadata"]["lines"] == 2

    listing = client.get(f"/v1/objects/{obj['object_id']}/assets", headers=headers).json()["items"]
    assert {item["media_kind"] for item in listing} == {"AUDIO", "IMAGE", "TEXT"}


def test_evaluation_metrics_and_health_score(client: TestClient) -> None:
    tokens = register(client, unique_name("evaluator"))
    headers = auth_headers(tokens)
    space = create_space(client, headers)
    obj = create_object(client, headers, space["space_id"], title="健康度样本")

    projected = client.post(
        "/v1/retrieval/documents", json={"object_id": obj["object_id"]}, headers=headers
    )
    assert projected.status_code == 201, projected.text

    searched = client.post(
        "/v1/retrieval/search",
        json={"query": "健康度 样本", "mode": "HYBRID", "limit": 5},
        headers=headers,
    )
    assert searched.status_code == 200, searched.text
    assert searched.json()["items"]

    metrics = client.get("/v1/maintenance/metrics", headers=headers)
    assert metrics.status_code == 200, metrics.text
    payload = metrics.json()
    assert 0 <= payload["health_score"] <= 100
    assert payload["grade"] in {"A", "B", "C", "D"}
    assert payload["retrieval"]["queries"] >= 1
    assert payload["coverage"]["active_objects"] >= 1
    assert payload["coverage"]["projected_objects"] >= 1
    assert 0.0 <= payload["coverage"]["projection_ratio"] <= 1.0
    assert payload["audit"]["intact"] is True
    assert payload["suggestions"]


def test_change_proposal_requires_approval(client: TestClient) -> None:
    owner = register(client, unique_name("owner"))
    owner_headers = auth_headers(owner)
    space = create_space(client, owner_headers)
    obj = create_object(client, owner_headers, space["space_id"], title="待变更记忆")

    proposed = client.post(
        f"/v1/objects/{obj['object_id']}/proposals",
        json={
            "title": "变更后的标题",
            "content": {"text": "由 Agent 提议的新内容"},
            "change_summary": "Agent 建议更新",
        },
        headers=owner_headers,
    )
    assert proposed.status_code == 201, proposed.text
    proposal = proposed.json()
    assert proposal["status"] == "PENDING"

    listing = client.get(f"/v1/objects/{obj['object_id']}/proposals", headers=owner_headers).json()["items"]
    assert len(listing) == 1

    agent = client.post(
        "/v1/principals",
        json={"principal_type": "AGENT", "display_name": unique_name("proposer"), "password": "Passw0rd!123"},
        headers=owner_headers,
    )
    assert agent.status_code == 201, agent.text
    agent_principal = agent.json()["principal_id"]
    granted = client.post(
        "/v1/grants",
        json={
            "resource_kind": "OBJECT",
            "resource_id": obj["object_id"],
            "grantee_principal_id": agent_principal,
            "permissions": ["READ"],
        },
        headers=owner_headers,
    )
    assert granted.status_code == 201, granted.text
    agent_login = client.post(
        "/v1/auth/login",
        json={"identifier": agent.json()["display_name"], "password": "Passw0rd!123"},
    )
    assert agent_login.status_code == 200, agent_login.text
    agent_headers = {"Authorization": f"Bearer {agent_login.json()['access_token']}"}

    forbidden = client.post(
        f"/v1/proposals/{proposal['proposal_id']}/decide",
        json={"approve": True, "note": "越权批准"},
        headers=agent_headers,
    )
    assert forbidden.status_code == 403

    approved = client.post(
        f"/v1/proposals/{proposal['proposal_id']}/decide",
        json={"approve": True, "note": "同意"},
        headers=owner_headers,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "APPROVED"
    assert approved.json()["version_no"] == 2

    updated = client.get(f"/v1/objects/{obj['object_id']}", headers=owner_headers).json()
    assert updated["title"] == "变更后的标题"
    assert "由 Agent 提议的新内容" in updated["content_text"]

    decided = client.get(f"/v1/objects/{obj['object_id']}/proposals", headers=owner_headers).json()["items"]
    assert decided[0]["status"] == "APPROVED"


def test_export_and_import(client: TestClient) -> None:
    owner = register(client, unique_name("porter"))
    headers = auth_headers(owner)
    space = create_space(client, headers)
    create_object(client, headers, space["space_id"], title="导出样本 A")
    create_object(client, headers, space["space_id"], title="导出样本 B")

    exported = client.get("/v1/export?limit=50", headers=headers)
    assert exported.status_code == 200, exported.text
    payload = exported.json()
    assert payload["count"] >= 2
    titles = {item["title"] for item in payload["objects"]}
    assert {"导出样本 A", "导出样本 B"} <= titles

    target = create_space(client, headers, name="导入目标")
    imported = client.post(
        "/v1/import",
        json={
            "items": [
                {
                    "space_id": target["space_id"],
                    "object_type": "KNOWLEDGE",
                    "title": "导入样本 A",
                    "content": {"text": "导入内容 A"},
                    "tags": ["imported"],
                },
                {
                    "space_id": target["space_id"],
                    "object_type": "NOTE",
                    "title": "导入样本 B",
                    "content": {"text": "导入内容 B"},
                },
            ]
        },
        headers=headers,
    )
    assert imported.status_code == 201, imported.text
    assert imported.json()["created"] == 2

    listed = client.get(f"/v1/objects?space_id={target['space_id']}", headers=headers).json()["items"]
    assert {item["title"] for item in listed} == {"导入样本 A", "导入样本 B"}


def test_graph_and_backlinks_respect_visibility(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_headers = auth_headers(alice)
    bob_headers = auth_headers(bob)
    space = create_space(client, alice_headers, "图谱空间", "PROJECT")
    source = create_object(client, alice_headers, space["space_id"], "源记忆")
    target = create_object(client, alice_headers, space["space_id"], "目标记忆")

    relation = client.post(
        f"/v1/objects/{source['object_id']}/relations",
        json={"to_object_id": target["object_id"], "relation_type": "REFERENCES"},
        headers=alice_headers,
    )
    assert relation.status_code == 201, relation.text

    graph = client.get("/v1/graph", headers=alice_headers).json()
    node_ids = {node["id"] for node in graph["nodes"]}
    assert {source["object_id"], target["object_id"]} <= node_ids
    assert any(
        edge["source"] == source["object_id"] and edge["target"] == target["object_id"]
        for edge in graph["edges"]
    )
    assert graph["stats"]["nodes"] >= 2
    assert graph["stats"]["edges"] >= 1

    backlinks = client.get(f"/v1/objects/{target['object_id']}/backlinks", headers=alice_headers).json()
    assert backlinks["total"] == 1
    assert backlinks["items"][0]["object_id"] == source["object_id"]
    assert backlinks["items"][0]["relation_type"] == "REFERENCES"

    # 其他主体的私人图谱不可见，反链也不泄露
    bob_graph = client.get("/v1/graph", headers=bob_headers).json()
    assert bob_graph["nodes"] == []
    assert client.get(f"/v1/objects/{target['object_id']}/backlinks", headers=bob_headers).status_code == 404


def test_object_pins_are_per_principal(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_headers = auth_headers(alice)
    bob_headers = auth_headers(bob)
    space = create_space(client, alice_headers)
    obj = create_object(client, alice_headers, space["space_id"], "收藏样本")

    assert client.put(f"/v1/objects/{obj['object_id']}/pin", headers=alice_headers).json()["pinned"] is True

    pins = client.get("/v1/pins", headers=alice_headers).json()["items"]
    assert [item["object_id"] for item in pins] == [obj["object_id"]]

    filtered = client.get("/v1/objects?pinned=true", headers=alice_headers).json()["items"]
    assert [item["object_id"] for item in filtered] == [obj["object_id"]]

    # 收藏是个人视图：其他主体既看不到，也无权收藏不可见对象
    assert client.get("/v1/pins", headers=bob_headers).json()["items"] == []
    assert client.put(f"/v1/objects/{obj['object_id']}/pin", headers=bob_headers).status_code == 404

    assert client.delete(f"/v1/objects/{obj['object_id']}/pin", headers=alice_headers).json()["pinned"] is False
    assert client.get("/v1/pins", headers=alice_headers).json()["items"] == []


def test_collections_organize_objects_per_principal(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_headers = auth_headers(alice)
    bob_headers = auth_headers(bob)
    space = create_space(client, alice_headers)
    first = create_object(client, alice_headers, space["space_id"], "验收主题 A")
    second = create_object(client, alice_headers, space["space_id"], "验收主题 B")

    created = client.post(
        "/v1/collections",
        json={"name": "验收主题", "description": "围绕验收标准的记忆", "color": "#10b981"},
        headers=alice_headers,
    )
    assert created.status_code == 201, created.text
    collection_id = created.json()["collection_id"]

    duplicate = client.post(
        "/v1/collections", json={"name": "验收主题"}, headers=alice_headers
    )
    assert duplicate.status_code == 409, "同名集合必须冲突"

    for obj in (first, second):
        added = client.post(
            f"/v1/collections/{collection_id}/items",
            json={"object_id": obj["object_id"]},
            headers=alice_headers,
        )
        assert added.status_code == 201, added.text

    items = client.get(f"/v1/collections/{collection_id}/items", headers=alice_headers).json()["items"]
    assert {item["object_id"] for item in items} == {first["object_id"], second["object_id"]}

    listed = client.get("/v1/collections", headers=alice_headers).json()["items"]
    assert listed[0]["item_count"] == 2

    removed = client.delete(
        f"/v1/collections/{collection_id}/items/{first['object_id']}", headers=alice_headers
    )
    assert removed.status_code == 200
    assert len(client.get(f"/v1/collections/{collection_id}/items", headers=alice_headers).json()["items"]) == 1

    # 集合是个人组织视图：他人不可见，也不能往别人的集合里塞对象
    assert client.get("/v1/collections", headers=bob_headers).json()["items"] == []
    assert (
        client.post(
            f"/v1/collections/{collection_id}/items",
            json={"object_id": first["object_id"]},
            headers=bob_headers,
        ).status_code
        == 404
    )


def test_search_filters_by_tag_source_and_time(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)
    tagged = client.post(
        "/v1/objects",
        json={
            "space_id": space["space_id"],
            "object_type": "KNOWLEDGE",
            "title": "带标签的验收记忆",
            "content": {"text": "蓝鲸项目的验收口径"},
            "tags": ["验收"],
        },
        headers=headers,
    ).json()
    plain = create_object(client, headers, space["space_id"], "普通验收记忆")
    for obj in (tagged, plain):
        client.post("/v1/retrieval/documents", json={"object_id": obj["object_id"]}, headers=headers)

    by_tag = client.post(
        "/v1/retrieval/search",
        json={"query": "验收", "mode": "HYBRID", "tag": "验收"},
        headers=headers,
    ).json()["items"]
    assert [item["object_id"] for item in by_tag] == [tagged["object_id"]]

    by_source = client.post(
        "/v1/retrieval/search",
        json={"query": "验收", "mode": "HYBRID", "source_type": "USER_INPUT"},
        headers=headers,
    ).json()["items"]
    assert tagged["object_id"] in {item["object_id"] for item in by_source}

    future = client.post(
        "/v1/retrieval/search",
        json={"query": "验收", "mode": "HYBRID", "created_after": "2099-01-01T00:00:00Z"},
        headers=headers,
    ).json()["items"]
    assert future == []


def test_webhook_dispatch_marks_events_published(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_headers = auth_headers(alice)
    bob_headers = auth_headers(bob)
    space = create_space(client, alice_headers)
    subscription = client.post(
        "/v1/webhooks",
        json={
            "name": f"验收钩子-{uuid.uuid4().hex[:6]}",
            "target_url": "https://example.com/dsh-hook",
            "secret": "hook-secret",
            "event_types": ["memory.object.created"],
        },
        headers=alice_headers,
    )
    assert subscription.status_code == 201, subscription.text

    calls: list[str] = []
    monkeypatch.setattr(webhooks, "_post", lambda url, body, secret, event_type: calls.append(event_type) or 200)

    obj = create_object(client, alice_headers, space["space_id"], "Webhook 触发的记忆")
    result = client.post("/v1/webhooks/dispatch", headers=alice_headers).json()
    assert result["candidates"] >= 1
    assert result["delivered"] >= 1
    assert result["failed"] == 0
    assert "memory.object.created" in calls

    deliveries = client.get("/v1/webhooks/deliveries", headers=alice_headers).json()["items"]
    assert any(item["status"] == "DELIVERED" for item in deliveries)

    published = client.get("/v1/outbox?status=PUBLISHED", headers=alice_headers).json()["items"]
    assert any(item["aggregate_id"] == obj["object_id"] for item in published)

    # 订阅按主体隔离：bob 看不到 alice 的订阅
    assert client.get("/v1/webhooks", headers=bob_headers).json()["items"] == []


def test_webhook_dispatch_retries_and_records_failure(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)
    client.post(
        "/v1/webhooks",
        json={
            "name": f"失败钩子-{uuid.uuid4().hex[:6]}",
            "target_url": "https://example.com/broken-hook",
            "event_types": [],
        },
        headers=headers,
    )

    def unreachable(url, body, secret, event_type):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(webhooks, "_post", unreachable)
    obj = create_object(client, headers, space["space_id"], "投递失败的记忆")
    result = client.post("/v1/webhooks/dispatch", headers=headers).json()
    assert result["failed"] >= 1
    assert result["delivered"] == 0

    deliveries = client.get("/v1/webhooks/deliveries", headers=headers).json()["items"]
    assert deliveries[0]["status"] == "FAILED"
    assert "connection refused" in (deliveries[0]["error"] or "")

    pending = client.get("/v1/outbox?status=PENDING", headers=headers).json()["items"]
    retried = [item for item in pending if item["aggregate_id"] == obj["object_id"]]
    assert retried and retried[0]["attempts"] >= 1


def test_ask_memory_answers_with_citations(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)
    obj = create_object(client, headers, space["space_id"], "蓝鲸项目验收标准")
    client.post("/v1/retrieval/documents", json={"object_id": obj["object_id"]}, headers=headers)

    captured: dict = {}

    def fake_chat(messages):
        captured["messages"] = messages
        return "验收标准由项目负责人确认。[1]"

    monkeypatch.setattr(answering, "chat_completion", fake_chat)
    body = client.post(
        "/v1/retrieval/ask",
        json={"question": "蓝鲸项目的验收标准是什么？"},
        headers=headers,
    )
    assert body.status_code == 200, body.text
    payload = body.json()
    assert payload["status"] == "ANSWERED"
    assert payload["degraded"] is False
    assert payload["answer"].startswith("验收标准")
    assert payload["citations"][0]["object_id"] == obj["object_id"]
    assert "蓝鲸项目验收标准" in captured["messages"][-1]["content"]


def test_ask_memory_degrades_when_model_unavailable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)
    obj = create_object(client, headers, space["space_id"], "蓝鲸项目验收标准")
    client.post("/v1/retrieval/documents", json={"object_id": obj["object_id"]}, headers=headers)

    def unavailable(messages):
        raise AppError("SERVICE_UNAVAILABLE", "vLLM 不可达", 503, "CHAT-UPSTREAM")

    monkeypatch.setattr(answering, "chat_completion", unavailable)
    payload = client.post(
        "/v1/retrieval/ask",
        json={"question": "蓝鲸项目的验收标准是什么？"},
        headers=headers,
    ).json()
    assert payload["status"] == "DEGRADED"
    assert payload["degraded"] is True
    assert payload["answer"] is None
    assert payload["degraded_reason"].startswith("CHAT-UPSTREAM")
    assert payload["citations"], "降级时仍要返回证据列表"


def test_ask_falls_back_to_keyword_when_embedding_unavailable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)
    obj = create_object(client, headers, space["space_id"], "蓝鲸项目验收标准")
    client.post("/v1/retrieval/documents", json={"object_id": obj["object_id"]}, headers=headers)

    def embedding_down(text):
        raise AppError("SERVICE_UNAVAILABLE", "vLLM 向量服务不可用", 503, "EMBEDDING-UPSTREAM")

    monkeypatch.setattr(embedding, "embed", embedding_down)
    monkeypatch.setattr(answering, "chat_completion", lambda messages: "基于关键词证据的回答。[1]")

    payload = client.post(
        "/v1/retrieval/ask",
        json={"question": "蓝鲸项目的验收标准是什么？"},
        headers=headers,
    ).json()
    assert payload["status"] == "ANSWERED"
    assert payload["retrieval_degraded"].startswith("EMBEDDING-UPSTREAM")
    assert payload["citations"][0]["object_id"] == obj["object_id"]


def test_tags_overview_aggregates_and_filters(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_headers = auth_headers(alice)
    bob_headers = auth_headers(bob)
    first_space = create_space(client, alice_headers, "标签空间一")
    second_space = create_space(client, alice_headers, "标签空间二")

    client.post(
        "/v1/objects",
        json={
            "space_id": first_space["space_id"],
            "object_type": "KNOWLEDGE",
            "title": "带两个标签的记忆",
            "content": {"text": "验收与记忆"},
            "tags": ["验收", "记忆"],
        },
        headers=alice_headers,
    )
    client.post(
        "/v1/objects",
        json={
            "space_id": first_space["space_id"],
            "object_type": "NOTE",
            "title": "只带验收标签",
            "content": {"text": "验收"},
            "tags": ["验收"],
        },
        headers=alice_headers,
    )
    client.post(
        "/v1/objects",
        json={
            "space_id": second_space["space_id"],
            "object_type": "NOTE",
            "title": "另一个空间的标签",
            "content": {"text": "测试"},
            "tags": ["测试"],
        },
        headers=alice_headers,
    )

    all_tags = client.get("/v1/tags", headers=alice_headers).json()["items"]
    counts = {item["tag"]: item["object_count"] for item in all_tags}
    assert counts["验收"] == 2
    assert counts["记忆"] == 1
    assert counts["测试"] == 1

    scoped = client.get(f"/v1/tags?space_id={first_space['space_id']}", headers=alice_headers).json()["items"]
    assert {item["tag"] for item in scoped} == {"验收", "记忆"}

    assert client.get("/v1/tags", headers=bob_headers).json()["items"] == []


def test_embedding_status_reports_provider_and_probe(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)

    status = client.get("/v1/retrieval/embedding", headers=headers).json()
    assert status["provider"] == "vllm"
    assert status["dimension"] == 1024
    assert status["probed"] is False
    assert status["ok"] is None

    probed = client.get("/v1/retrieval/embedding?probe=true", headers=headers).json()
    assert probed["probed"] is True
    assert probed["ok"] is True
    assert probed["vector_dim"] == 1024
    assert probed["latency_ms"] is not None


def test_space_migrate_and_delete(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    source = create_space(client, headers, "迁移源空间")
    target = create_space(client, headers, "迁移目标空间")
    obj = create_object(client, headers, source["space_id"], "待迁移记忆")

    migrated = client.post(
        f"/v1/spaces/{source['space_id']}/migrate",
        json={"target_space_id": target["space_id"]},
        headers=headers,
    )
    assert migrated.status_code == 200, migrated.text
    assert migrated.json()["moved_objects"] == 1
    assert client.get(f"/v1/objects/{obj['object_id']}", headers=headers).json()["space_id"] == target["space_id"]

    blocked = client.delete(f"/v1/spaces/{target['space_id']}", headers=headers)
    assert blocked.status_code == 409
    assert "SPACE-NOT-EMPTY" in blocked.text

    deleted = client.delete(f"/v1/spaces/{source['space_id']}", headers=headers)
    assert deleted.status_code == 200, deleted.text
    spaces = client.get("/v1/spaces?include_archived=true", headers=headers).json()["items"]
    assert source["space_id"] not in {item["space_id"] for item in spaces}

    same_target = client.post(
        f"/v1/spaces/{target['space_id']}/migrate",
        json={"target_space_id": target["space_id"]},
        headers=headers,
    )
    assert same_target.status_code == 422
    assert "SPACE-SAME-TARGET" in same_target.text


def test_space_tree_returns_hierarchy(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    headers = auth_headers(alice)
    parent = create_space(client, headers, "私人根空间", "PRIVATE")
    child = client.post(
        "/v1/spaces",
        json={"space_type": "PROJECT", "name": "子项目", "parent_space_id": parent["space_id"]},
        headers=headers,
    )
    assert child.status_code == 201, child.text

    tree = client.get("/v1/spaces/tree", headers=headers).json()
    flat = tree["flat"]
    child_entry = next(item for item in flat if item["space_id"] == child.json()["space_id"])
    assert child_entry["depth"] == 1
    assert child_entry["path"] == ["私人根空间", "子项目"]
    parent_entry = next(item for item in flat if item["space_id"] == parent["space_id"])
    assert parent_entry["depth"] == 0

    bob_tree = client.get("/v1/spaces/tree", headers=auth_headers(bob)).json()
    assert bob_tree["total"] == 0


def test_timeline_aggregates_days_and_respects_visibility(client: TestClient) -> None:
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_headers = auth_headers(alice)
    space = create_space(client, alice_headers)
    obj = create_object(client, alice_headers, space["space_id"], "时间流记忆")

    timeline = client.get(
        f"/v1/timeline?start={today}&end={today}", headers=alice_headers
    )
    assert timeline.status_code == 200, timeline.text
    payload = timeline.json()
    assert payload["timezone"] == "Asia/Shanghai"
    assert len(payload["days"]) == 1
    assert payload["days"][0]["date"] == today
    assert payload["days"][0]["created"] == 1
    assert payload["days"][0]["updated"] == 1
    assert [item["object_id"] for item in payload["items"]] == [obj["object_id"]]

    bob_timeline = client.get(
        f"/v1/timeline?start={today}&end={today}", headers=auth_headers(bob)
    ).json()
    assert bob_timeline["items"] == []
    assert bob_timeline["days"][0]["created"] == 0

    invalid = client.get(f"/v1/timeline?start={today}&end=2000-01-01", headers=alice_headers)
    assert invalid.status_code == 422
    assert "TIMELINE-RANGE" in invalid.text


def test_daily_note_is_get_or_create_and_private(client: TestClient) -> None:
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_headers = auth_headers(alice)
    bob_headers = auth_headers(bob)
    space = create_space(client, alice_headers)

    missing = client.get(f"/v1/daily-notes/{today}", headers=alice_headers).json()
    assert missing["object"] is None

    first = client.post(
        f"/v1/daily-notes/{today}",
        json={"space_id": space["space_id"]},
        headers=alice_headers,
    )
    assert first.status_code == 200, first.text
    assert first.json()["created"] is True
    object_id = first.json()["object"]["object_id"]
    assert "daily" in first.json()["object"]["tags"]
    assert f"daily-{today}" in first.json()["object"]["tags"]

    second = client.post(f"/v1/daily-notes/{today}", headers=alice_headers)
    assert second.status_code == 200, second.text
    assert second.json()["created"] is False
    assert second.json()["object"]["object_id"] == object_id

    fetched = client.get(f"/v1/daily-notes/{today}", headers=alice_headers).json()
    assert fetched["object"]["object_id"] == object_id

    # 日记可以通过普通对象接口改写内容
    updated = client.patch(
        f"/v1/objects/{object_id}",
        json={"content": {"text": "今天完成了每日笔记与日历视图"}},
        headers=alice_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["current_version_no"] == 2

    # 其他主体既看不到、也会创建自己的日记
    assert client.get(f"/v1/daily-notes/{today}", headers=bob_headers).json()["object"] is None
    bob_space = create_space(client, bob_headers, "Bob 的私人空间")
    bob_note = client.post(
        f"/v1/daily-notes/{today}",
        json={"space_id": bob_space["space_id"]},
        headers=bob_headers,
    ).json()
    assert bob_note["created"] is True
    assert bob_note["object"]["object_id"] != object_id


def test_canvas_boards_and_cards(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_headers = auth_headers(alice)
    bob_headers = auth_headers(bob)
    space = create_space(client, alice_headers)
    obj = create_object(client, alice_headers, space["space_id"], "画布上的记忆")

    board = client.post(
        "/v1/canvas/boards", json={"name": "路线图", "description": "季度规划"}, headers=alice_headers
    )
    assert board.status_code == 201, board.text
    board_id = board.json()["board_id"]

    duplicate = client.post("/v1/canvas/boards", json={"name": "路线图"}, headers=alice_headers)
    assert duplicate.status_code == 409
    assert "CANVAS-NAME" in duplicate.text

    card = client.post(
        f"/v1/canvas/boards/{board_id}/cards",
        json={"object_id": obj["object_id"], "x": 40, "y": 60},
        headers=alice_headers,
    )
    assert card.status_code == 201, card.text
    card_id = card.json()["card_id"]
    assert card.json()["x"] == 40

    note = client.post(
        f"/v1/canvas/boards/{board_id}/cards",
        json={"text_note": "下季度重点：记忆图谱", "x": 320, "y": 60},
        headers=alice_headers,
    )
    assert note.status_code == 201, note.text

    empty = client.post(
        f"/v1/canvas/boards/{board_id}/cards", json={"x": 0, "y": 0}, headers=alice_headers
    )
    assert empty.status_code == 422
    assert "CANVAS-CARD-EMPTY" in empty.text

    detail = client.get(f"/v1/canvas/boards/{board_id}", headers=alice_headers).json()
    assert len(detail["cards"]) == 2
    linked = next(item for item in detail["cards"] if item["object_id"] == obj["object_id"])
    assert linked["object_title"] == "画布上的记忆"
    assert linked["content_preview"]

    moved = client.patch(
        f"/v1/canvas/cards/{card_id}", json={"x": 150, "y": 200}, headers=alice_headers
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["x"] == 150

    assert client.patch(
        f"/v1/canvas/cards/{card_id}", json={"x": 0}, headers=bob_headers
    ).status_code == 404
    assert client.get(f"/v1/canvas/boards/{board_id}", headers=bob_headers).status_code == 404
    assert client.post(
        f"/v1/canvas/boards/{board_id}/cards",
        json={"object_id": obj["object_id"]},
        headers=bob_headers,
    ).status_code == 404

    deleted = client.delete(f"/v1/canvas/cards/{card_id}", headers=alice_headers)
    assert deleted.status_code == 200
    assert len(client.get(f"/v1/canvas/boards/{board_id}", headers=alice_headers).json()["cards"]) == 1

    boards = client.get("/v1/canvas/boards", headers=alice_headers).json()["items"]
    assert boards[0]["card_count"] == 1
    assert client.get("/v1/canvas/boards", headers=bob_headers).json()["items"] == []

    assert client.delete(f"/v1/canvas/boards/{board_id}", headers=alice_headers).status_code == 200
    assert client.get(f"/v1/canvas/boards/{board_id}", headers=alice_headers).status_code == 404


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
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    return {"agent": agent, "headers": headers}


def _agent_space(client: TestClient, agent_headers: dict, name: str) -> dict:
    space = client.post(
        "/v1/spaces",
        json={"space_type": "PRIVATE", "name": name, "description": "Agent 自主创建"},
        headers=agent_headers,
    )
    assert space.status_code == 201, space.text
    return space.json()


def test_agent_self_service_and_persona_gate(client: TestClient) -> None:
    rico = register(client, unique_name("rico"))
    rico_headers = auth_headers(rico)
    rico_id = rico["principal"]["principal_id"]
    agent = _create_agent(client, rico_headers, unique_name("jinyue"))
    agent_headers = agent["headers"]
    agent_id = agent["agent"]["principal_id"]

    # Agent 首次接入后自主建空间、写记忆，无需人类再次审批
    space = _agent_space(client, agent_headers, "烬月 · 私人记忆")
    created = client.post(
        "/v1/objects",
        json={
            "space_id": space["space_id"],
            "object_type": "NOTE",
            "title": "烬月的私人记忆",
            "content": {"text": "只有获得 Persona 授权后才能阅读。"},
            "tags": ["daily", "private"],
        },
        headers=agent_headers,
    )
    assert created.status_code == 201, created.text
    object_id = created.json()["object_id"]

    # 人类不能直接读正文
    assert client.get(f"/v1/objects/{object_id}", headers=rico_headers).status_code == 404
    assert client.get(f"/v1/spaces/{space['space_id']}", headers=rico_headers).status_code == 404

    # 但观察室能看到元数据
    observatory = client.get(f"/v1/agents/{agent_id}/observatory", headers=rico_headers)
    assert observatory.status_code == 200, observatory.text
    data = observatory.json()
    assert data["object_count"] == 1
    assert data["space_count"] == 1
    assert data["daily_count"] == 1
    assert "content" not in json.dumps(data)

    star = client.get(f"/v1/agents/{agent_id}/memory-map", headers=rico_headers)
    assert star.status_code == 200, star.text
    map_data = star.json()
    assert len(map_data["nodes"]) == 1
    node = map_data["nodes"][0]
    assert node["title"] == "烬月的私人记忆"
    assert node["granted"] is False
    assert "content" not in node

    # 点击未授权记忆 → Persona 提示
    denied = client.get(f"/v1/agents/{agent_id}/memories/{object_id}", headers=rico_headers)
    assert denied.status_code == 403
    assert "PERSONA-GRANT-REQUIRED" in denied.text
    assert "此记忆尚未获得 Persona 授权" in denied.text

    # Agent 授权后可读，且授权可被 Agent 自己收回
    grant = client.post(
        "/v1/grants",
        json={
            "resource_kind": "OBJECT",
            "resource_id": object_id,
            "grantee_principal_id": rico_id,
            "permissions": ["READ"],
        },
        headers=agent_headers,
    )
    assert grant.status_code == 201, grant.text
    granted = client.get(f"/v1/agents/{agent_id}/memories/{object_id}", headers=rico_headers)
    assert granted.status_code == 200, granted.text
    assert granted.json()["access"] == "GRANTED"
    assert client.get(f"/v1/objects/{object_id}", headers=rico_headers).status_code == 200
    assert client.get(f"/v1/agents/{agent_id}/memory-map", headers=rico_headers).json()["nodes"][0][
        "granted"
    ] is True

    revoked = client.post(
        f"/v1/grants/{grant.json()['grant_id']}/revoke",
        json={"reason": "收回 Persona 授权"},
        headers=agent_headers,
    )
    assert revoked.status_code == 200, revoked.text
    assert client.get(f"/v1/agents/{agent_id}/memories/{object_id}", headers=rico_headers).status_code == 403
    assert client.get(f"/v1/objects/{object_id}", headers=rico_headers).status_code == 404


def test_agent_isolation_between_owners_and_humans(client: TestClient) -> None:
    rico = register(client, unique_name("rico"))
    mira = register(client, unique_name("mira"))
    rico_headers = auth_headers(rico)
    mira_headers = auth_headers(mira)

    agent_a = _create_agent(client, rico_headers, unique_name("gpt"))
    agent_b = _create_agent(client, mira_headers, unique_name("gpt"))
    assert agent_a["agent"]["principal_id"] != agent_b["agent"]["principal_id"]
    assert agent_a["agent"]["owner_principal_id"] == rico["principal"]["principal_id"]
    assert agent_b["agent"]["owner_principal_id"] == mira["principal"]["principal_id"]

    space_a = _agent_space(client, agent_a["headers"], "user1 的 gpt 空间")
    space_b = _agent_space(client, agent_b["headers"], "user2 的 gpt 空间")
    obj_a = client.post(
        "/v1/objects",
        json={
            "space_id": space_a["space_id"],
            "object_type": "NOTE",
            "title": "user1/gpt 的私有记忆",
            "content": {"text": "A"},
        },
        headers=agent_a["headers"],
    ).json()
    obj_b = client.post(
        "/v1/objects",
        json={
            "space_id": space_b["space_id"],
            "object_type": "NOTE",
            "title": "user2/gpt 的私有记忆",
            "content": {"text": "B"},
        },
        headers=agent_b["headers"],
    ).json()

    # Agent 之间互不可见
    assert client.get(f"/v1/objects/{obj_b['object_id']}", headers=agent_a["headers"]).status_code == 404
    assert client.get(f"/v1/spaces/{space_b['space_id']}", headers=agent_a["headers"]).status_code == 404
    agent_a_spaces = client.get("/v1/spaces", headers=agent_a["headers"]).json()["items"]
    assert [item["space_id"] for item in agent_a_spaces] == [space_a["space_id"]]
    agent_a_objects = client.get("/v1/objects?limit=50", headers=agent_a["headers"]).json()["items"]
    assert [item["object_id"] for item in agent_a_objects] == [obj_a["object_id"]]
    rico_objects = client.get("/v1/objects?limit=100", headers=rico_headers).json()["items"]
    assert obj_a["object_id"] not in {item["object_id"] for item in rico_objects}
    assert obj_b["object_id"] not in {item["object_id"] for item in rico_objects}

    # Agent 看不到另一个 Agent，只能看到自己与归属人类
    visible = client.get("/v1/principals", headers=agent_a["headers"]).json()["items"]
    visible_ids = {item["principal_id"] for item in visible}
    assert agent_a["agent"]["principal_id"] in visible_ids
    assert rico["principal"]["principal_id"] in visible_ids
    assert agent_b["agent"]["principal_id"] not in visible_ids

    # 人类的观察室只包含自己名下的 Agent
    assert client.get(f"/v1/agents/{agent_b['agent']['principal_id']}/observatory", headers=rico_headers).status_code == 404
    rico_agents = client.get("/v1/agents/mine", headers=rico_headers).json()["items"]
    assert [item["agent_id"] for item in rico_agents] == [agent_a["agent"]["principal_id"]]
    mira_agents = client.get("/v1/agents/mine", headers=mira_headers).json()["items"]
    assert [item["agent_id"] for item in mira_agents] == [agent_b["agent"]["principal_id"]]

    # 人类彼此也看不到对方 Agent 的空间
    assert client.get(f"/v1/spaces/{space_b['space_id']}", headers=rico_headers).status_code == 404


def test_agent_cannot_read_human_organization_space(client: TestClient) -> None:
    human = register(client, unique_name("owner"))
    headers = auth_headers(human)
    org = create_space(client, headers, "公司大脑", "ORGANIZATION")
    obj = create_object(client, headers, org["space_id"], "组织知识")
    agent = _create_agent(client, headers, unique_name("orgagent"))
    agent_headers = agent["headers"]

    # 组织空间对 Agent 默认不可见，除非显式授权
    assert client.get(f"/v1/spaces/{org['space_id']}", headers=agent_headers).status_code == 404
    assert client.get(f"/v1/objects/{obj['object_id']}", headers=agent_headers).status_code == 404
    assert client.get("/v1/spaces", headers=agent_headers).json()["items"] == []

    grant = client.post(
        "/v1/grants",
        json={
            "resource_kind": "SPACE",
            "resource_id": org["space_id"],
            "grantee_principal_id": agent["agent"]["principal_id"],
            "permissions": ["READ"],
        },
        headers=headers,
    )
    assert grant.status_code == 201, grant.text
    assert client.get(f"/v1/spaces/{org['space_id']}", headers=agent_headers).status_code == 200
    assert client.get(f"/v1/objects/{obj['object_id']}", headers=agent_headers).status_code == 200


def test_agent_organize_records_completion(client: TestClient) -> None:
    rico = register(client, unique_name("rico"))
    rico_headers = auth_headers(rico)
    agent = _create_agent(client, rico_headers, unique_name("organizer"))
    agent_headers = agent["headers"]
    agent_id = agent["agent"]["principal_id"]
    space = _agent_space(client, agent_headers, "整理测试空间")
    client.post(
        "/v1/objects",
        json={
            "space_id": space["space_id"],
            "object_type": "NOTE",
            "title": "待整理记忆",
            "content": {"text": "整理任务记录测试"},
        },
        headers=agent_headers,
    )

    assert client.post("/v1/agents/me/organize", headers=rico_headers).status_code == 403
    job = client.post("/v1/agents/me/organize", headers=agent_headers)
    assert job.status_code == 200, job.text
    assert job.json()["status"] == "COMPLETED"
    assert job.json()["summary"]["objects"] == 1
    assert job.json()["summary"]["duplicate_groups"] == 0
    assert job.json()["summary"]["stale_objects"] == 0
    assert "skipped" in job.json()["summary"]

    observatory = client.get(f"/v1/agents/{agent_id}/observatory", headers=rico_headers).json()
    assert observatory["last_organized_at"] is not None
    assert observatory["last_job"]["status"] == "COMPLETED"
    assert observatory["last_job"]["summary"]["objects"] == 1



