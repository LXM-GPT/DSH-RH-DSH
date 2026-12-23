"""记忆系统完整性：自动投影、旧版本清理、彻底删除、整理容错、到期巡检与认证表 RLS。"""

from __future__ import annotations

import base64
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from dsh_api import embedding
from dsh_api.config import settings
from dsh_api.db import admin_scope, session_scope
from dsh_api.errors import AppError
from dsh_api.services import lifecycle

from .conftest import auth_headers, create_object, create_space, register, unique_name


def test_write_auto_projects_and_replaces_old_version(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)
    obj = create_object(client, headers, space["space_id"], title="自动投影词")

    hits = client.post(
        "/v1/retrieval/search",
        json={"query": "自动投影词", "mode": "KEYWORD", "limit": 5},
        headers=headers,
    ).json()["items"]
    assert any(item["object_id"] == obj["object_id"] for item in hits)

    updated = client.patch(
        f"/v1/objects/{obj['object_id']}",
        json={"content": {"text": "新版本独特词"}},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text

    old = client.post(
        "/v1/retrieval/search",
        json={"query": "自动投影词", "mode": "KEYWORD", "limit": 5},
        headers=headers,
    ).json()["items"]
    assert all(item["object_id"] != obj["object_id"] for item in old)

    new = client.post(
        "/v1/retrieval/search",
        json={"query": "新版本独特词", "mode": "KEYWORD", "limit": 5},
        headers=headers,
    ).json()["items"]
    assert any(item["object_id"] == obj["object_id"] for item in new)


def test_write_with_embedding_down_keeps_keyword_search(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)

    def embedding_down(texts=None, timeout_seconds=None):
        raise AppError("SERVICE_UNAVAILABLE", "vLLM 向量服务不可用", 503, "EMBEDDING-UPSTREAM")

    monkeypatch.setattr(embedding, "embed_many", embedding_down)
    obj = create_object(client, headers, space["space_id"], title="离线分词词")

    hits = client.post(
        "/v1/retrieval/search",
        json={"query": "离线分词词", "mode": "KEYWORD", "limit": 5},
        headers=headers,
    ).json()["items"]
    assert any(item["object_id"] == obj["object_id"] for item in hits)

    def embed_down(text, timeout_seconds=None):
        raise AppError("SERVICE_UNAVAILABLE", "vLLM 向量服务不可用", 503, "EMBEDDING-UPSTREAM")

    monkeypatch.setattr(embedding, "embed", embed_down)
    hybrid = client.post(
        "/v1/retrieval/search",
        json={"query": "离线分词词", "mode": "HYBRID", "limit": 5},
        headers=headers,
    ).json()
    assert hybrid["degraded"] is True
    assert any(item["object_id"] == obj["object_id"] for item in hybrid["items"])


def test_deletion_purges_assets_proposals_provenance_and_idempotency(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)
    created = client.post(
        "/v1/objects",
        json={
            "space_id": space["space_id"],
            "object_type": "NOTE",
            "title": "待彻底擦除",
            "content": {"text": "敏感正文"},
        },
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert created.status_code == 201, created.text
    obj_id = created.json()["object_id"]

    raw = "敏感附件内容".encode()
    uploaded = client.post(
        f"/v1/objects/{obj_id}/assets/upload",
        json={
            "filename": "secret.txt",
            "mime_type": "text/plain",
            "content_base64": base64.b64encode(raw).decode(),
        },
        headers=headers,
    )
    assert uploaded.status_code == 201, uploaded.text
    asset = uploaded.json()
    asset_path = Path(settings.dsh_asset_dir).resolve() / asset["object_key"]
    assert asset_path.exists()

    assert client.post(
        f"/v1/objects/{obj_id}/proposals",
        json={"title": "敏感提议", "content": {"text": "提议正文"}, "change_summary": "测试"},
        headers=headers,
    ).status_code == 201
    assert client.post(
        f"/v1/objects/{obj_id}/provenance",
        json={"source_type": "USER_INPUT", "source_ref": "test", "source_excerpt": "敏感摘录"},
        headers=headers,
    ).status_code == 201
    assert client.put(f"/v1/objects/{obj_id}/pin", headers=headers).status_code == 200

    created_req = client.post(
        "/v1/deletions",
        json={"target_kind": "OBJECT", "target_id": obj_id, "reason": "彻底擦除"},
        headers=headers,
    )
    assert created_req.status_code == 201, created_req.text
    request_id = created_req.json()["request_id"]
    planned = client.post(f"/v1/deletions/{request_id}/plan", headers=headers)
    assert planned.status_code == 201, planned.text
    assert len(planned.json()["items"]) == 6

    executed = client.post(f"/v1/deletions/{request_id}/execute", headers=headers)
    assert executed.status_code == 201, executed.text
    assert not asset_path.exists()

    verified = client.post(f"/v1/deletions/{request_id}/verify", headers=headers)
    assert verified.status_code == 200, verified.text
    assert verified.json()["result"] == "PASS", verified.json()
    evidence = verified.json()["evidence"]
    for key in (
        "live_objects",
        "segments",
        "embeddings",
        "unscrubbed_versions",
        "assets",
        "unscoped_proposals",
        "unscoped_provenance",
        "unscoped_idempotency",
        "relations",
        "pins",
        "collection_items",
        "snapshots",
    ):
        assert evidence[key] == 0, (key, evidence)

    listing = client.get(f"/v1/objects/{obj_id}/assets", headers=headers)
    if listing.status_code == 200:
        assert listing.json()["items"] == []


def test_agent_organize_tolerates_embedding_outage(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    rico = register(client, unique_name("rico"))
    rico_headers = auth_headers(rico)
    created_agent = client.post(
        "/v1/principals",
        json={"principal_type": "AGENT", "display_name": unique_name("organizer"), "password": "Passw0rd!123"},
        headers=rico_headers,
    )
    assert created_agent.status_code == 201, created_agent.text
    name = created_agent.json()["display_name"]
    login = client.post("/v1/auth/login", json={"identifier": name, "password": "Passw0rd!123"})
    agent_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    space = client.post(
        "/v1/spaces",
        json={"space_type": "PRIVATE", "name": "整理容错空间"},
        headers=agent_headers,
    ).json()
    obj = create_object(client, agent_headers, space["space_id"], title="整理保底词")

    def embedding_down(texts, timeout_seconds=None):
        raise AppError("SERVICE_UNAVAILABLE", "vLLM 向量服务不可用", 503, "EMBEDDING-UPSTREAM")

    monkeypatch.setattr(embedding, "embed_many", embedding_down)

    job = client.post("/v1/agents/me/organize", headers=agent_headers)
    assert job.status_code == 200, job.text
    payload = job.json()
    assert payload["status"] == "COMPLETED"
    assert payload["summary"]["skipped"] == []

    hits = client.post(
        "/v1/retrieval/search",
        json={"query": "整理保底词", "mode": "KEYWORD", "limit": 5},
        headers=agent_headers,
    ).json()["items"]
    assert any(item["object_id"] == obj["object_id"] for item in hits)


def test_global_lifecycle_expiry_runs_across_principals(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    headers = auth_headers(alice)
    space = create_space(client, headers)
    created = client.post(
        "/v1/objects",
        json={
            "space_id": space["space_id"],
            "object_type": "EVENT",
            "title": "后台过期样本",
            "content": {"text": "过期内容"},
            "expires_at": "2020-01-01T00:00:00Z",
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    obj_id = created.json()["object_id"]

    with admin_scope() as session:
        result = lifecycle.expire_due_global(session)
    assert result["expired"] >= 1

    fetched = client.get(f"/v1/objects/{obj_id}", headers=headers)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["status"] == "ARCHIVED"


def test_auth_tables_rls_hides_cross_account_rows(client: TestClient) -> None:
    alice = register(client, unique_name("alice"))
    bob = register(client, unique_name("bob"))
    alice_id = uuid.UUID(alice["principal"]["principal_id"])
    bob_id = uuid.UUID(bob["principal"]["principal_id"])

    with session_scope(alice_id, ("memory:read",)) as session:
        assert session.execute(
            text("SELECT count(*) FROM dsh.principals WHERE principal_id = :b"),
            {"b": str(bob_id)},
        ).scalar_one() == 0
        assert session.execute(
            text("SELECT count(*) FROM dsh.principal_credentials WHERE principal_id = :b"),
            {"b": str(bob_id)},
        ).scalar_one() == 0
        assert session.execute(
            text("SELECT count(*) FROM dsh.refresh_tokens WHERE principal_id = :b"),
            {"b": str(bob_id)},
        ).scalar_one() == 0
        assert session.execute(
            text("SELECT count(*) FROM dsh.principals WHERE principal_id = :a"),
            {"a": str(alice_id)},
        ).scalar_one() == 1

    # 无主体上下文的认证会话仍需能查询主体（登录/刷新）
    with session_scope() as session:
        assert session.execute(
            text("SELECT count(*) FROM dsh.principals WHERE principal_id = :b"),
            {"b": str(bob_id)},
        ).scalar_one() == 1
