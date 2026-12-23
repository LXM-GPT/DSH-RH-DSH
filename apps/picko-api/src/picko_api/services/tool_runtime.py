"""P11 工具运行时。

LOCAL / HTTP / MCP 三类适配器真实执行调用，并在执行前做统一安全检查：
只允许 http/https、超时上限 10s、响应体截断到 64KB，所有失败都归一为
``ToolExecutionFailure``，由服务层记录调用日志后返回给调用方。
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx

from ..config import settings
from ..url_guard import OutboundUrlError, validate_outbound_url

MAX_TIMEOUT_SECONDS = 10.0
MAX_RESPONSE_BYTES = 65536
ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
LOCAL_HANDLERS = {"echo", "text.stats", "json.parse", "hash.sha256", "time.now", "uuid.v4"}


class ToolExecutionFailure(Exception):
    def __init__(self, code: str, message: str, output: Any = None, safety: str = "ALLOWED") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.output = output
        self.safety = safety


def parse_config(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def output_digest(output: Any) -> str:
    material = json.dumps(output, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def run(tool: dict[str, Any], arguments: dict[str, Any]) -> tuple[Any, int, str]:
    """执行一次工具调用，返回 (输出, 耗时毫秒, 安全判定)。"""
    config = parse_config(tool.get("config"))
    started = time.perf_counter()
    try:
        if tool["kind"] == "LOCAL":
            output, safety = _local(config, arguments)
        elif tool["kind"] == "HTTP":
            output, safety = _http(config, arguments)
        elif tool["kind"] == "MCP":
            output, safety = _mcp(config, arguments, tool["name"])
        else:
            raise ToolExecutionFailure("TOOL-KIND-UNSUPPORTED", f"不支持的工具类型：{tool['kind']}", safety="BLOCKED")
    except ToolExecutionFailure:
        raise
    except Exception as exc:  # 适配器内部异常统一归一
        raise ToolExecutionFailure("TOOL-RUNTIME-ERROR", str(exc)) from None
    latency_ms = int((time.perf_counter() - started) * 1000)
    return output, latency_ms, safety


# ---------------------------------------------------------------------------
# LOCAL：仅执行内置白名单处理器，不接触 shell / eval
# ---------------------------------------------------------------------------
def _local(config: dict[str, Any], arguments: dict[str, Any]) -> tuple[dict[str, Any], str]:
    handler = str(config.get("handler") or "echo")
    if handler not in LOCAL_HANDLERS:
        raise ToolExecutionFailure(
            "TOOL-HANDLER-UNKNOWN", f"未知本地处理器：{handler}", safety="BLOCKED"
        )
    if handler == "echo":
        return {"echo": arguments}, "ALLOWED"
    if handler == "text.stats":
        content = str(arguments.get("text", ""))
        lines = content.count("\n") + (1 if content and not content.endswith("\n") else 0)
        return {"chars": len(content), "lines": lines, "words": len(content.split())}, "ALLOWED"
    if handler == "json.parse":
        try:
            parsed = json.loads(str(arguments.get("text", "{}")))
        except json.JSONDecodeError as exc:
            raise ToolExecutionFailure("TOOL-BAD-ARGUMENT", f"JSON 解析失败：{exc}") from None
        return {"parsed": parsed}, "ALLOWED"
    if handler == "hash.sha256":
        raw = str(arguments.get("text", "")).encode("utf-8")
        return {"sha256": hashlib.sha256(raw).hexdigest()}, "ALLOWED"
    if handler == "time.now":
        return {"utc": datetime.now(UTC).isoformat()}, "ALLOWED"
    return {"uuid": str(uuid.uuid4())}, "ALLOWED"


# ---------------------------------------------------------------------------
# HTTP / MCP 公共部分
# ---------------------------------------------------------------------------
def _checked_url(url: str) -> str:
    if not url:
        raise ToolExecutionFailure("TOOL-ENDPOINT-MISSING", "工具未配置 endpoint", safety="BLOCKED")
    parsed = urlparse(url)
    if parsed.scheme not in ALLOWED_SCHEMES:
        raise ToolExecutionFailure(
            "TOOL-SCHEME-BLOCKED", f"不允许的协议：{parsed.scheme or 'unknown'}", safety="BLOCKED"
        )
    if not parsed.netloc:
        raise ToolExecutionFailure("TOOL-ENDPOINT-INVALID", "endpoint 缺少主机名", safety="BLOCKED")
    try:
        validate_outbound_url(url, settings.picko_tool_allow_private)
    except OutboundUrlError as exc:
        raise ToolExecutionFailure("TOOL-URL-BLOCKED", str(exc), safety="BLOCKED") from None
    return url


def _timeout(config: dict[str, Any]) -> float:
    try:
        value = float(config.get("timeout", 5))
    except (TypeError, ValueError):
        value = 5.0
    return min(max(value, 0.5), MAX_TIMEOUT_SECONDS)


def _headers(config: dict[str, Any]) -> dict[str, str]:
    raw = config.get("headers") or {}
    if not isinstance(raw, dict):
        return {}
    return {str(key): str(value) for key, value in raw.items()}


def _client(timeout: float) -> httpx.Client:
    return httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False)


def _http(config: dict[str, Any], arguments: dict[str, Any]) -> tuple[dict[str, Any], str]:
    url = _checked_url(str(config.get("url") or ""))
    method = str(config.get("method") or "POST").upper()
    if method not in ALLOWED_METHODS:
        raise ToolExecutionFailure("TOOL-METHOD-BLOCKED", f"不允许的方法：{method}", safety="BLOCKED")
    try:
        with _client(_timeout(config)) as client:
            if method == "GET":
                response = client.get(url, params=arguments, headers=_headers(config))
            else:
                response = client.request(method, url, json=arguments, headers=_headers(config))
    except httpx.TimeoutException:
        raise ToolExecutionFailure("TOOL-TIMEOUT", "工具调用超时") from None
    except httpx.HTTPError as exc:
        raise ToolExecutionFailure("TOOL-UNREACHABLE", f"工具不可达：{exc}") from None

    content = response.content
    truncated = len(content) > MAX_RESPONSE_BYTES
    text = content[:MAX_RESPONSE_BYTES].decode("utf-8", errors="replace")
    try:
        body: Any = json.loads(text)
    except json.JSONDecodeError:
        body = text
    output = {"status_code": response.status_code, "body": body, "truncated": truncated}
    safety = "TRUNCATED" if truncated else "ALLOWED"
    if response.status_code >= 400:
        raise ToolExecutionFailure(
            "TOOL-UPSTREAM-ERROR", f"上游返回 HTTP {response.status_code}", output=output, safety=safety
        )
    return output, safety


def _mcp(config: dict[str, Any], arguments: dict[str, Any], name: str) -> tuple[dict[str, Any], str]:
    transport = str(config.get("transport") or "http").lower()
    if transport != "http":
        raise ToolExecutionFailure(
            "TOOL-TRANSPORT-UNSUPPORTED", f"暂不支持的 MCP 传输方式：{transport}", safety="BLOCKED"
        )
    url = _checked_url(str(config.get("url") or ""))
    payload = {
        "jsonrpc": "2.0",
        "id": str(uuid.uuid4()),
        "method": "tools/call",
        "params": {"name": str(config.get("tool") or name), "arguments": arguments},
    }
    headers = {"Accept": "application/json, text/event-stream", **_headers(config)}
    try:
        with _client(_timeout(config)) as client:
            response = client.post(url, json=payload, headers=headers)
    except httpx.TimeoutException:
        raise ToolExecutionFailure("TOOL-TIMEOUT", "MCP 调用超时") from None
    except httpx.HTTPError as exc:
        raise ToolExecutionFailure("TOOL-UNREACHABLE", f"MCP 不可达：{exc}") from None

    content = response.content
    truncated = len(content) > MAX_RESPONSE_BYTES
    text = content[:MAX_RESPONSE_BYTES].decode("utf-8", errors="replace").strip()
    if text.startswith("event:") or text.startswith("data:"):
        chunks = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
        text = chunks[-1] if chunks else ""
    try:
        body = json.loads(text) if text else {}
    except json.JSONDecodeError:
        raise ToolExecutionFailure(
            "TOOL-BAD-RESPONSE", "MCP 返回不是合法 JSON", output={"raw": text[:1000]},
            safety="TRUNCATED" if truncated else "ALLOWED",
        ) from None
    safety = "TRUNCATED" if truncated else "ALLOWED"
    if response.status_code >= 400:
        raise ToolExecutionFailure(
            "TOOL-UPSTREAM-ERROR", f"MCP 返回 HTTP {response.status_code}", output=body, safety=safety
        )
    if isinstance(body, dict) and body.get("error"):
        failure = body["error"]
        message = failure.get("message") if isinstance(failure, dict) else str(failure)
        raise ToolExecutionFailure("TOOL-REMOTE-ERROR", message or "MCP 返回错误", output=body, safety=safety)
    result = body.get("result") if isinstance(body, dict) else body
    return {"result": result, "truncated": truncated}, safety
