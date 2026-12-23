"""MCP stdio → streamable HTTP 桥接。

桌面端（Trae / Cursor / Claude Desktop / DSH stdio 模式）只需启动本进程，
由它把 newline-delimited JSON-RPC 转发到 DSH-RH 的 `/mcp`，令牌只从环境变量
读取，不写进客户端配置文件和命令行参数。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx

DEFAULT_URL = "http://127.0.0.1:8001/mcp"
DEFAULT_TIMEOUT = 120.0


def _load_token() -> str:
    token = os.environ.get("DSHRH_TOKEN", "").strip()
    if token:
        return token
    token_file = os.environ.get("DSHRH_TOKEN_FILE", "").strip()
    if token_file:
        return Path(token_file).read_text(encoding="utf-8").strip()
    raise SystemExit("DSH-RH MCP 桥接缺少 DSHRH_TOKEN（或 DSHRH_TOKEN_FILE）")


def _jsonrpc_error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _parse_sse(text: str) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        data_lines = [
            line[len("data:") :].strip()
            for line in block.split("\n")
            if line.startswith("data:")
        ]
        if not data_lines:
            continue
        raw = "\n".join(data_lines)
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, list):
            messages.extend(item for item in parsed if isinstance(item, dict))
        elif isinstance(parsed, dict):
            messages.append(parsed)
    return messages


class Bridge:
    def __init__(
        self,
        url: str,
        token: str,
        client: httpx.Client | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self.url = url
        self.token = token
        self._client = client or httpx.Client(timeout=timeout, trust_env=False)
        self._owns_client = client is None
        self.protocol_version: str | None = None
        self.session_id: str | None = None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.protocol_version:
            headers["MCP-Protocol-Version"] = self.protocol_version
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers

    def handle_message(self, message: Any) -> list[dict[str, Any]]:
        request_id = message.get("id") if isinstance(message, dict) else None
        is_notification = isinstance(message, dict) and "id" not in message
        try:
            response = self._client.post(self.url, json=message, headers=self._headers())
        except httpx.HTTPError as exc:
            if is_notification:
                return []
            return [_jsonrpc_error(request_id, -32000, f"桥接无法访问 DSH-RH：{type(exc).__name__}")]

        if response.status_code == 202:
            return []
        if response.status_code == 401:
            return [] if is_notification else [
                _jsonrpc_error(request_id, -32001, "DSH-RH 认证失败：令牌无效或已过期")
            ]

        content_type = response.headers.get("content-type", "")
        messages: list[dict[str, Any]] = []
        if "text/event-stream" in content_type:
            messages = _parse_sse(response.text)
        else:
            try:
                parsed = response.json()
            except ValueError:
                parsed = None
            if isinstance(parsed, list):
                messages = [item for item in parsed if isinstance(item, dict)]
            elif isinstance(parsed, dict):
                messages = [parsed]
        if response.status_code >= 400 and not messages:
            if is_notification:
                return []
            return [
                _jsonrpc_error(
                    request_id, -32000, f"DSH-RH 返回 HTTP {response.status_code}"
                )
            ]

        # 记录会话与协商后的协议版本，供后续请求携带
        session_id = response.headers.get("mcp-session-id")
        if session_id:
            self.session_id = session_id
        for item in messages:
            result = item.get("result")
            if isinstance(result, dict) and isinstance(result.get("protocolVersion"), str):
                self.protocol_version = result["protocolVersion"]
        if is_notification:
            return []
        return messages

    def handle_line(self, line: str) -> list[dict[str, Any]]:
        line = line.strip()
        if not line:
            return []
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            return [_jsonrpc_error(None, -32700, "Parse error")]
        if isinstance(message, list):
            output: list[dict[str, Any]] = []
            for item in message:
                output.extend(self.handle_message(item))
            return output
        return self.handle_message(message)


def main() -> None:
    url = os.environ.get("DSHRH_MCP_URL", DEFAULT_URL).strip() or DEFAULT_URL
    token = _load_token()
    timeout = float(os.environ.get("DSHRH_TIMEOUT", DEFAULT_TIMEOUT))
    debug = os.environ.get("DSHRH_DEBUG", "").strip() not in ("", "0", "false", "False")
    bridge = Bridge(url, token, timeout=timeout)
    try:
        for line in sys.stdin:
            for message in bridge.handle_line(line):
                sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
                sys.stdout.flush()
                if debug:
                    print(f"[dsh-rh-mcp] -> {message.get('id')}", file=sys.stderr)
    except KeyboardInterrupt:
        pass
    finally:
        bridge.close()


if __name__ == "__main__":
    main()
