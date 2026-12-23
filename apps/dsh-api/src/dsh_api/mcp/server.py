"""MCP Server（JSON-RPC over Streamable HTTP）：把记忆能力暴露给外部 AI 客户端。

实现遵循 MCP Streamable HTTP 的关键约定：
- 通知（无 id）返回 202 且不带 JSON-RPC 响应体；
- initialize 协商协议版本，支持 ping、tools/list、tools/call、批量请求；
- tools/call 的权限/业务错误以 `result.isError` 返回，协议错误用 JSON-RPC error；
- 不泄露内部异常细节，未知异常只记录日志。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from ..db import session_scope
from ..deps import CurrentPrincipal
from ..errors import AppError
from .registry import find_tool, list_tools

logger = logging.getLogger(__name__)

SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")
LATEST_PROTOCOL_VERSION = "2025-06-18"
INSTRUCTIONS = (
    "DSH-RH 记忆基础设施。先调用 space_list 找到可用空间，再用 memory_search / memory_list / "
    "memory_get 读取记忆，用 memory_create / memory_append 写入。所有调用受令牌作用域与空间权限约束。"
)


@dataclass
class McpResult:
    status_code: int
    body: Any = None


def _text(payload: Any) -> dict[str, Any]:
    return {
        "content": [
            {"type": "text", "text": json.dumps(payload, ensure_ascii=False, default=str)}
        ]
    }


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _tool_error(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _negotiate_version(requested: Any) -> str:
    if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS:
        return requested
    return LATEST_PROTOCOL_VERSION


def _handle_one(message: Any, principal: CurrentPrincipal) -> dict[str, Any] | None:
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        request_id = message.get("id") if isinstance(message, dict) else None
        return _error(request_id, -32600, "Invalid Request")
    if "method" not in message and "id" not in message:
        return None
    request_id = message.get("id")
    method = message.get("method")
    if not isinstance(method, str):
        return _error(request_id, -32600, "Invalid Request")

    # 任何通知都不产生 JSON-RPC 响应
    if method.startswith("notifications/") or "id" not in message:
        return None

    if method == "initialize":
        params = message.get("params")
        requested = params.get("protocolVersion") if isinstance(params, dict) else None
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": _negotiate_version(requested),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "dsh-memory", "version": "0.1.0"},
                "instructions": INSTRUCTIONS,
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {"tools": list_tools(principal)},
        }
    if method == "tools/call":
        params = message.get("params")
        if not isinstance(params, dict):
            return _error(request_id, -32602, "Invalid params")
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(name, str) or not isinstance(arguments, dict):
            return _error(request_id, -32602, "Invalid params")
        tool = find_tool(name)
        if tool is None:
            return _error(request_id, -32602, f"Unknown tool: {name}")
        if tool.required_scope not in principal.scopes:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": _tool_error(f"权限不足：需要作用域 {tool.required_scope}"),
            }
        try:
            with session_scope(principal.principal_id, principal.scopes) as session:
                output = tool.handler(session, principal, arguments)
        except AppError as exc:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": _tool_error(f"{exc.constraint or exc.error_code}：{exc.message}"),
            }
        except Exception:
            logger.exception("mcp tool failed: tool=%s principal=%s", name, principal.principal_id)
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": _tool_error("工具执行失败，请稍后重试"),
            }
        return {"jsonrpc": "2.0", "id": request_id, "result": _text(output)}

    return _error(request_id, -32601, f"Method not found: {method}")


def handle(payload: Any, principal: CurrentPrincipal) -> McpResult:
    if isinstance(payload, list):
        if not payload:
            return McpResult(200, _error(None, -32600, "Invalid Request"))
        responses = [
            response
            for message in payload
            if (response := _handle_one(message, principal)) is not None
        ]
        if not responses:
            return McpResult(202, None)
        return McpResult(200, responses)
    response = _handle_one(payload, principal)
    if response is None:
        return McpResult(202, None)
    return McpResult(200, response)
