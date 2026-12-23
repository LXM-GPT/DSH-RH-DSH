"""桥接契约测试：MockTransport 校验请求头、通知、SSE 与错误映射。"""

from __future__ import annotations

import json

import httpx

from dsh_rh_mcp_bridge.cli import Bridge


def make_bridge(handler) -> Bridge:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return Bridge("http://dsh.test/mcp", "dsh_pat_demo", client=client)


def test_initialize_records_protocol_and_sends_auth() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.headers.get("mcp-protocol-version") is None:
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "result": {"protocolVersion": "2025-06-18"},
                },
                headers={"Mcp-Session-Id": "session-1"},
            )
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 2, "result": {}})

    bridge = make_bridge(handler)
    first = bridge.handle_line(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}))
    assert first[0]["result"]["protocolVersion"] == "2025-06-18"
    assert seen[-1].headers["authorization"] == "Bearer dsh_pat_demo"
    assert bridge.protocol_version == "2025-06-18"
    assert bridge.session_id == "session-1"

    bridge.handle_line(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}))
    assert seen[-1].headers["mcp-protocol-version"] == "2025-06-18"
    assert seen[-1].headers["mcp-session-id"] == "session-1"


def test_notification_returns_no_output_and_sse_is_parsed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        if payload["method"].startswith("notifications/"):
            return httpx.Response(202)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text='event: message\ndata: {"jsonrpc":"2.0","id":3,"result":{"tools":[]}}\n\n',
        )

    bridge = make_bridge(handler)
    assert bridge.handle_line(
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
    ) == []
    messages = bridge.handle_line(json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}))
    assert messages == [{"jsonrpc": "2.0", "id": 3, "result": {"tools": []}}]


def test_auth_failure_and_parse_error_map_to_jsonrpc_errors() -> None:
    bridge = make_bridge(lambda request: httpx.Response(401, json={"error": "unauthorized"}))
    messages = bridge.handle_line(json.dumps({"jsonrpc": "2.0", "id": 9, "method": "tools/list"}))
    assert messages[0]["error"]["code"] == -32001
    assert bridge.handle_line(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})) == []

    parse_error = bridge.handle_line("{not-json")
    assert parse_error[0]["error"]["code"] == -32700
