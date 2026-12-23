"""SDK 契约测试：用 MockTransport 校验请求形状与令牌行为，不依赖真实服务。"""

from __future__ import annotations

import json

import httpx
import pytest

from dsh_sdk import DshClient, DshError


def build(handler) -> DshClient:
    client = DshClient("http://dsh.test")
    client._http = httpx.Client(base_url="http://dsh.test", transport=httpx.MockTransport(handler))
    return client


def test_login_stores_tokens_and_authorizes_requests() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v1/auth/login":
            return httpx.Response(200, json={"access_token": "a-1", "refresh_token": "r-1"})
        return httpx.Response(200, json={"items": [{"title": "记忆"}]})

    client = build(handler)
    tokens = client.login("rico", "Passw0rd!123")
    assert tokens["access_token"] == "a-1"
    assert client.headers["Authorization"] == "Bearer a-1"

    items = client.list_objects(tag="验收")
    assert items == [{"title": "记忆"}]
    assert seen[-1].headers["Authorization"] == "Bearer a-1"
    assert seen[-1].url.params["tag"] == "验收"


def test_create_object_payload_and_error_mapping() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/auth/login":
            return httpx.Response(200, json={"access_token": "a-2", "refresh_token": "r-2"})
        if request.url.path == "/v1/objects":
            captured.update(json.loads(request.content))
            return httpx.Response(201, json={"object_id": "obj-1", "current_version_no": 1})
        return httpx.Response(403, json={"code": "NOT_AUTHORIZED", "message": "无权访问"})

    client = build(handler)
    client.login("rico", "x")
    created = client.create_object("space-1", "FACT", "标题", {"text": "内容"}, tags=["验收"])
    assert created["object_id"] == "obj-1"
    assert captured["tags"] == ["验收"]
    assert captured["space_id"] == "space-1"

    with pytest.raises(DshError) as excinfo:
        client.search("验收")
    assert excinfo.value.status_code == 403
    assert excinfo.value.code == "NOT_AUTHORIZED"


def test_request_paths_match_contract() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v1/auth/register":
            return httpx.Response(201, json={"tokens": {"access_token": "a-3", "refresh_token": "r-3"}})
        if request.url.path == "/v1/audit/integrity":
            return httpx.Response(200, json={"intact": True})
        if request.url.path == "/v1/deletions":
            return httpx.Response(201, json={"request_id": "d-1"})
        return httpx.Response(404, json={"error_code": "NOT_FOUND", "message": "不存在"})

    client = build(handler)
    client.register("rico", "Passw0rd!123", bootstrap_secret="bootstrap")
    assert client.headers["Authorization"] == "Bearer a-3"

    assert client.verify_audit_chain()["intact"] is True
    assert seen[-1].url.path == "/v1/audit/integrity"

    client.request_deletion("OBJECT", "obj-1", "清理")
    assert seen[-1].url.path == "/v1/deletions"
    body = json.loads(seen[-1].content)
    assert body["target_kind"] == "OBJECT"
    assert body["target_id"] == "obj-1"

    with pytest.raises(DshError) as excinfo:
        client.list_tokens()
    assert excinfo.value.code == "NOT_FOUND"

    client.use_token("dsh_pat_demo")
    assert client.headers["Authorization"] == "Bearer dsh_pat_demo"
