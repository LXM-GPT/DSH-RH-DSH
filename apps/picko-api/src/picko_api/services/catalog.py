"""P2 Provider / P3 接入端点 / P4 Agent 身份 / P5 能力 / P11 工具注册。"""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import security
from ..errors import error
from . import tool_runtime


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------
def create_provider(session: Session, user_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            INSERT INTO picko.providers(owner_user_id, name, kind, adapter, base_url, api_key_cipher)
            VALUES (:u, :n, :k, :a, :b, :c)
            RETURNING provider_id, name, kind, adapter, base_url, status, last_verified_at, created_at
            """
        ),
        {
            "u": str(user_id),
            "n": payload.name,
            "k": payload.kind,
            "a": payload.adapter,
            "b": payload.base_url,
            "c": security.encrypt_secret(payload.api_key) if payload.api_key else None,
        },
    ).mappings().one()
    for capability in payload.capabilities:
        session.execute(
            text(
                """
                INSERT INTO picko.provider_capabilities(provider_id, capability)
                VALUES (:p, :c) ON CONFLICT DO NOTHING
                """
            ),
            {"p": str(row["provider_id"]), "c": capability},
        )
    result = dict(row)
    result["has_credential"] = bool(payload.api_key)
    return result


def list_providers(session: Session, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT p.provider_id, p.name, p.kind, p.adapter, p.base_url, p.status,
                   (p.api_key_cipher IS NOT NULL) AS has_credential,
                   p.last_verified_at,
                   p.last_probe_status, p.last_probe_latency_ms, p.last_probe_error, p.last_probe_at,
                   p.monthly_token_limit, p.cost_per_1k_prompt, p.cost_per_1k_completion, p.default_model,
                   p.created_at,
                   coalesce(array_agg(c.capability) FILTER (WHERE c.capability IS NOT NULL),
                            ARRAY[]::text[]) AS capabilities
            FROM picko.providers p
            LEFT JOIN picko.provider_capabilities c ON c.provider_id = p.provider_id
            WHERE p.owner_user_id = :u
            GROUP BY p.provider_id
            ORDER BY p.created_at DESC
            """
        ),
        {"u": str(user_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def verify_provider(session: Session, user_id: uuid.UUID, provider_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT provider_id, api_key_cipher, adapter FROM picko.providers
            WHERE provider_id = :p AND owner_user_id = :u
            """
        ),
        {"p": str(provider_id), "u": str(user_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "Provider 不存在", "PROVIDER-NOT-FOUND")
    if not row["api_key_cipher"]:
        raise error("VALIDATION_FAILED", "该 Provider 没有录入凭证", "NO-CREDENTIAL")
    security.decrypt_secret(row["api_key_cipher"])
    session.execute(
        text("UPDATE picko.providers SET last_verified_at = now() WHERE provider_id = :p"),
        {"p": str(provider_id)},
    )
    return {
        "provider_id": str(provider_id),
        "status": "VERIFIED",
        "adapter": row["adapter"],
        "verified_at": datetime.now(UTC),
    }


def probe_provider(session: Session, user_id: uuid.UUID, provider_id: uuid.UUID) -> dict[str, Any]:
    """P2.12 Provider 可用性监控：对 base_url 做带超时的探活并记录结果。"""
    row = session.execute(
        text(
            """
            SELECT provider_id, name, kind, adapter, base_url, api_key_cipher
            FROM picko.providers WHERE provider_id = :p AND owner_user_id = :u
            """
        ),
        {"p": str(provider_id), "u": str(user_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "Provider 不存在", "PROVIDER-NOT-FOUND")

    latency_ms: int | None = None
    message: str | None = None
    if row["base_url"]:
        url = row["base_url"]
        if not url.startswith(("http://", "https://")):
            url = f"http://{url}"
        started = time.perf_counter()
        try:
            with httpx.Client(timeout=3.0, trust_env=False, follow_redirects=False) as client:
                response = client.get(url)
            latency_ms = int((time.perf_counter() - started) * 1000)
            if response.status_code >= 400:
                probe_status = "DEGRADED"
                message = f"HTTP {response.status_code}"
            else:
                probe_status = "HEALTHY"
        except httpx.TimeoutException:
            latency_ms = int((time.perf_counter() - started) * 1000)
            probe_status, message = "UNHEALTHY", "探活超时"
        except httpx.HTTPError as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            probe_status, message = "UNHEALTHY", f"不可达：{exc}"
    elif row["api_key_cipher"]:
        try:
            security.decrypt_secret(row["api_key_cipher"])
            probe_status = "CREDENTIAL_OK"
        except Exception:
            probe_status, message = "UNHEALTHY", "凭证无法解密"
    else:
        probe_status, message = "UNCONFIGURED", "缺少 base_url 与凭证"

    session.execute(
        text(
            """
            UPDATE picko.providers
            SET last_probe_status = :s,
                last_probe_latency_ms = :l,
                last_probe_error = :e,
                last_probe_at = now()
            WHERE provider_id = :p
            """
        ),
        {"s": probe_status, "l": latency_ms, "e": message, "p": str(provider_id)},
    )
    return {
        "provider_id": str(provider_id),
        "status": probe_status,
        "latency_ms": latency_ms,
        "error": message,
        "probed_at": datetime.now(UTC),
    }


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------
def create_agent(session: Session, user_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    if payload.provider_id is not None:
        exists = session.execute(
            text("SELECT 1 FROM picko.providers WHERE provider_id = :p AND owner_user_id = :u"),
            {"p": str(payload.provider_id), "u": str(user_id)},
        ).scalar()
        if not exists:
            raise error("NOT_FOUND", "Provider 不存在", "PROVIDER-NOT-FOUND")
    row = session.execute(
        text(
            """
            INSERT INTO picko.agents
                (owner_user_id, name, persona, description, runtime_kind, provider_id,
                 model_name, endpoint_kind, capability_tags)
            VALUES (:u, :n, :persona, :d, :rk, :p, :m, :ek, :tags)
            RETURNING agent_id, name, persona, description, status, runtime_kind, provider_id,
                      model_name, endpoint_kind, capability_tags, created_at
            """
        ),
        {
            "u": str(user_id),
            "n": payload.name,
            "persona": payload.persona,
            "d": payload.description,
            "rk": payload.runtime_kind,
            "p": str(payload.provider_id) if payload.provider_id else None,
            "m": payload.model_name,
            "ek": payload.endpoint_kind,
            "tags": list(payload.capability_tags),
        },
    ).mappings().one()
    for capability in payload.capabilities:
        session.execute(
            text(
                """
                INSERT INTO picko.agent_capabilities(agent_id, capability)
                VALUES (:a, :c) ON CONFLICT DO NOTHING
                """
            ),
            {"a": str(row["agent_id"]), "c": capability},
        )
    return dict(row)


def list_agents(session: Session, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT a.agent_id, a.name, a.persona, a.status, a.runtime_kind, a.provider_id,
                   a.model_name, a.endpoint_kind, a.capability_tags,
                   a.success_count, a.failure_count, a.created_at,
                   coalesce(array_agg(c.capability) FILTER (WHERE c.capability IS NOT NULL),
                            ARRAY[]::text[]) AS capabilities
            FROM picko.agents a
            LEFT JOIN picko.agent_capabilities c ON c.agent_id = a.agent_id
            WHERE a.owner_user_id = :u
            GROUP BY a.agent_id
            ORDER BY a.created_at DESC
            """
        ),
        {"u": str(user_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def update_agent(session: Session, user_id: uuid.UUID, agent_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    result = session.execute(
        text(
            """
            UPDATE picko.agents
            SET persona = coalesce(:persona, persona),
                description = coalesce(:d, description),
                status = coalesce(:s, status),
                provider_id = coalesce(:p, provider_id),
                model_name = coalesce(:m, model_name),
                runtime_kind = coalesce(:rk, runtime_kind)
            WHERE agent_id = :a AND owner_user_id = :u
            RETURNING agent_id, name, persona, description, status, runtime_kind, provider_id, model_name
            """
        ),
        {
            "persona": payload.persona,
            "d": payload.description,
            "s": payload.status,
            "p": str(payload.provider_id) if payload.provider_id else None,
            "m": payload.model_name,
            "rk": payload.runtime_kind,
            "a": str(agent_id),
            "u": str(user_id),
        },
    ).mappings().first()
    if not result:
        raise error("NOT_FOUND", "Agent 不存在", "AGENT-NOT-FOUND")
    return dict(result)


def add_endpoint(session: Session, user_id: uuid.UUID, agent_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    owns = session.execute(
        text("SELECT 1 FROM picko.agents WHERE agent_id = :a AND owner_user_id = :u"),
        {"a": str(agent_id), "u": str(user_id)},
    ).scalar()
    if not owns:
        raise error("NOT_FOUND", "Agent 不存在", "AGENT-NOT-FOUND")
    row = session.execute(
        text(
            """
            INSERT INTO picko.agent_endpoints(agent_id, kind, address, auth_mode)
            VALUES (:a, :k, :addr, :auth)
            RETURNING endpoint_id, agent_id, kind, address, auth_mode, status, created_at
            """
        ),
        {"a": str(agent_id), "k": payload.kind, "addr": payload.address, "auth": payload.auth_mode},
    ).mappings().one()
    return dict(row)


# ---------------------------------------------------------------------------
# 工具注册表
# ---------------------------------------------------------------------------
def create_tool(session: Session, user_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            INSERT INTO picko.tools(owner_user_id, name, kind, description, input_schema, config, version)
            VALUES (:u, :n, :k, :d, CAST(:s AS jsonb), CAST(:cfg AS jsonb), :v)
            RETURNING tool_id, name, kind, description, input_schema, config, version, status, created_at
            """
        ),
        {
            "u": str(user_id),
            "n": payload.name,
            "k": payload.kind,
            "d": payload.description,
            "s": json.dumps(payload.input_schema, ensure_ascii=False),
            "cfg": json.dumps(payload.config, ensure_ascii=False),
            "v": payload.version,
        },
    ).mappings().one()
    return dict(row)


def list_tools(session: Session, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT tool_id, name, kind, description, input_schema, config, version, status, created_at
            FROM picko.tools WHERE owner_user_id = :u ORDER BY created_at DESC
            """
        ),
        {"u": str(user_id)},
    ).mappings().all()
    return [dict(r) for r in rows]


def grant_tool(session: Session, user_id: uuid.UUID, tool_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    owns = session.execute(
        text("SELECT 1 FROM picko.tools WHERE tool_id = :t AND owner_user_id = :u"),
        {"t": str(tool_id), "u": str(user_id)},
    ).scalar()
    if not owns:
        raise error("NOT_FOUND", "工具不存在", "TOOL-NOT-FOUND")
    session.execute(
        text(
            """
            INSERT INTO picko.tool_grants(tool_id, agent_id, permissions)
            VALUES (:t, :a, :p)
            ON CONFLICT (tool_id, agent_id)
            DO UPDATE SET permissions = EXCLUDED.permissions, status = 'ACTIVE'
            """
        ),
        {"t": str(tool_id), "a": str(payload.agent_id), "p": list(payload.permissions)},
    )
    return {"tool_id": str(tool_id), "agent_id": str(payload.agent_id), "status": "ACTIVE"}


def invoke_tool(session: Session, user_id: uuid.UUID, tool_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    tool = session.execute(
        text(
            """
            SELECT tool_id, name, kind, config, status
            FROM picko.tools WHERE tool_id = :t AND owner_user_id = :u
            """
        ),
        {"t": str(tool_id), "u": str(user_id)},
    ).mappings().first()
    if not tool:
        raise error("NOT_FOUND", "工具不存在", "TOOL-NOT-FOUND")
    if tool["status"] != "ACTIVE":
        raise error("CONFLICT", "工具已停用", "TOOL-DISABLED")

    grant = session.execute(
        text(
            """
            SELECT permissions FROM picko.tool_grants
            WHERE tool_id = :t AND agent_id = :a AND status = 'ACTIVE'
            """
        ),
        {"t": str(tool_id), "a": str(payload.agent_id)},
    ).scalar_one_or_none()
    input_digest = security.hash_token(json.dumps(payload.arguments, sort_keys=True, default=str))
    if not grant or "INVOKE" not in grant:
        _record_invocation(
            session,
            tool_id=tool_id,
            agent_id=payload.agent_id,
            task_id=payload.task_id,
            status="DENIED",
            input_digest=input_digest,
            error_code="TOOL-NOT-GRANTED",
            error_message="Agent 未被授予该工具",
            safety="BLOCKED",
        )
        # 拒绝日志需要在抛出 403 前落库，否则会被会话回滚
        session.commit()
        raise error("NOT_AUTHORIZED", "Agent 未被授予该工具", "TOOL-NOT-GRANTED")

    started = time.perf_counter()
    try:
        output, latency_ms, safety = tool_runtime.run(dict(tool), payload.arguments)
    except tool_runtime.ToolExecutionFailure as failure:
        failure_latency = int((time.perf_counter() - started) * 1000)
        invocation_id = _record_invocation(
            session,
            tool_id=tool_id,
            agent_id=payload.agent_id,
            task_id=payload.task_id,
            status="FAILED",
            input_digest=input_digest,
            output=failure.output,
            latency_ms=failure_latency,
            error_code=failure.code,
            error_message=failure.message,
            safety=failure.safety,
        )
        _bump_agent(session, payload.agent_id, success=False)
        return {
            "invocation_id": str(invocation_id),
            "tool_id": str(tool_id),
            "agent_id": str(payload.agent_id),
            "status": "FAILED",
            "error_code": failure.code,
            "error_message": failure.message,
            "output": failure.output,
            "latency_ms": failure_latency,
            "safety_verdict": failure.safety,
            "adapter": tool["kind"],
        }

    invocation_id = _record_invocation(
        session,
        tool_id=tool_id,
        agent_id=payload.agent_id,
        task_id=payload.task_id,
        status="SUCCEEDED",
        input_digest=input_digest,
        output=output,
        latency_ms=latency_ms,
        safety=safety,
    )
    _bump_agent(session, payload.agent_id, success=True)
    return {
        "invocation_id": str(invocation_id),
        "tool_id": str(tool_id),
        "agent_id": str(payload.agent_id),
        "status": "SUCCEEDED",
        "output": output,
        "latency_ms": latency_ms,
        "safety_verdict": safety,
        "adapter": tool["kind"],
    }


def _record_invocation(
    session: Session,
    *,
    tool_id: uuid.UUID,
    agent_id: uuid.UUID,
    task_id: uuid.UUID | None,
    status: str,
    input_digest: str,
    output: Any = None,
    latency_ms: int | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    safety: str | None = None,
) -> uuid.UUID:
    digest = tool_runtime.output_digest(output) if output is not None else None
    return session.execute(
        text(
            """
            INSERT INTO picko.tool_invocations
                (tool_id, agent_id, task_id, status, input_digest, output_digest, output,
                 latency_ms, error_code, error_message, safety_verdict)
            VALUES (:t, :a, :task, :s, :i, :od, CAST(:out AS jsonb), :lat, :ec, :em, :safety)
            RETURNING invocation_id
            """
        ),
        {
            "t": str(tool_id),
            "a": str(agent_id),
            "task": str(task_id) if task_id else None,
            "s": status,
            "i": input_digest,
            "od": digest,
            "out": json.dumps(output, ensure_ascii=False) if output is not None else None,
            "lat": latency_ms,
            "ec": error_code,
            "em": error_message,
            "safety": safety,
        },
    ).scalar_one()


def _bump_agent(session: Session, agent_id: uuid.UUID, *, success: bool) -> None:
    column = "success_count" if success else "failure_count"
    session.execute(
        text(f"UPDATE picko.agents SET {column} = {column} + 1 WHERE agent_id = :a"),
        {"a": str(agent_id)},
    )


def list_tool_invocations(
    session: Session, user_id: uuid.UUID, tool_id: uuid.UUID, limit: int = 20
) -> list[dict[str, Any]]:
    owns = session.execute(
        text("SELECT 1 FROM picko.tools WHERE tool_id = :t AND owner_user_id = :u"),
        {"t": str(tool_id), "u": str(user_id)},
    ).scalar()
    if not owns:
        raise error("NOT_FOUND", "工具不存在", "TOOL-NOT-FOUND")
    rows = session.execute(
        text(
            """
            SELECT i.invocation_id, i.tool_id, i.agent_id, a.name AS agent_name, i.task_id,
                   i.status, i.output, i.latency_ms, i.error_code, i.error_message,
                   i.safety_verdict, i.created_at
            FROM picko.tool_invocations i
            LEFT JOIN picko.agents a ON a.agent_id = i.agent_id
            WHERE i.tool_id = :t
            ORDER BY i.created_at DESC
            LIMIT :limit
            """
        ),
        {"t": str(tool_id), "limit": limit},
    ).mappings().all()
    return [dict(r) for r in rows]


def revoke_tool_grant(
    session: Session, user_id: uuid.UUID, tool_id: uuid.UUID, agent_id: uuid.UUID
) -> dict[str, Any]:
    owns = session.execute(
        text("SELECT 1 FROM picko.tools WHERE tool_id = :t AND owner_user_id = :u"),
        {"t": str(tool_id), "u": str(user_id)},
    ).scalar()
    if not owns:
        raise error("NOT_FOUND", "工具不存在", "TOOL-NOT-FOUND")
    session.execute(
        text(
            """
            UPDATE picko.tool_grants SET status = 'REVOKED'
            WHERE tool_id = :t AND agent_id = :a
            """
        ),
        {"t": str(tool_id), "a": str(agent_id)},
    )
    return {"tool_id": str(tool_id), "agent_id": str(agent_id), "status": "REVOKED"}
