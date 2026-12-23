"""P2/P3/P17 模型调用链：统一 OpenAI 兼容 chat/completions，带配额与计量。"""

from __future__ import annotations

import time
import uuid
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import security
from ..errors import AppError, error

# 只保留 OpenAI 兼容协议（vLLM / OpenAI / DeepSeek 等共享同一接口形状）
SUPPORTED_ADAPTERS = {"vllm", "openai", "deepseek", "openai_compatible"}


def chat_completion(
    base_url: str,
    api_key: str | None,
    model: str,
    messages: list[dict[str, str]],
    temperature: float,
    max_tokens: int | None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """调用 `{base_url}/chat/completions`，返回内容与 usage。"""
    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    body: dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature}
    if max_tokens:
        body["max_tokens"] = max_tokens
    with httpx.Client(timeout=timeout, trust_env=False) as client:
        response = client.post(url, headers=headers, json=body)
        response.raise_for_status()
        payload = response.json()
    choices = payload.get("choices") or []
    content = ((choices[0].get("message") or {}).get("content") if choices else "") or ""
    if not content.strip():
        raise error("SERVICE_UNAVAILABLE", "模型未返回内容", "PROVIDER-EMPTY")
    return {
        "content": content.strip(),
        "usage": payload.get("usage") or {},
        "model": payload.get("model") or model,
    }


def _provider(session: Session, user_id: uuid.UUID, provider_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT provider_id, name, adapter, base_url, api_key_cipher, status,
                   monthly_token_limit, cost_per_1k_prompt, cost_per_1k_completion, default_model
            FROM picko.providers
            WHERE provider_id = :p AND owner_user_id = :u
            """
        ),
        {"p": str(provider_id), "u": str(user_id)},
    ).mappings().first()
    if not row:
        raise error("NOT_FOUND", "Provider 不存在", "PROVIDER-NOT-FOUND")
    return dict(row)


def _month_tokens(session: Session, provider_id: uuid.UUID) -> int:
    return session.execute(
        text(
            """
            SELECT coalesce(sum(total_tokens), 0)
            FROM picko.provider_invocations
            WHERE provider_id = :p AND created_at >= date_trunc('month', now())
            """
        ),
        {"p": str(provider_id)},
    ).scalar_one()


def _record(
    session: Session,
    provider_id: uuid.UUID,
    user_id: uuid.UUID,
    model: str,
    status: str,
    prompt_tokens: int,
    completion_tokens: int,
    cost_usd: float,
    latency_ms: int,
    error_message: str | None,
    request_excerpt: str,
) -> uuid.UUID:
    return session.execute(
        text(
            """
            INSERT INTO picko.provider_invocations
                (provider_id, user_id, model, status, prompt_tokens, completion_tokens,
                 total_tokens, cost_usd, latency_ms, error, request_excerpt)
            VALUES (:p, :u, :m, :s, :pt, :ct, :tt, :cost, :lat, :err, :req)
            RETURNING invocation_id
            """
        ),
        {
            "p": str(provider_id),
            "u": str(user_id),
            "m": model,
            "s": status,
            "pt": prompt_tokens,
            "ct": completion_tokens,
            "tt": prompt_tokens + completion_tokens,
            "cost": cost_usd,
            "lat": latency_ms,
            "err": error_message,
            "req": request_excerpt[:400],
        },
    ).scalar_one()


def invoke(session: Session, user_id: uuid.UUID, provider_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    provider = _provider(session, user_id, provider_id)
    adapter = (provider["adapter"] or "").lower()
    if adapter not in SUPPORTED_ADAPTERS:
        raise error(
            "VALIDATION_FAILED",
            f"暂不支持的适配器 {provider['adapter']}，当前仅支持 OpenAI 兼容协议",
            "ADAPTER-NOT-SUPPORTED",
        )
    if not provider["base_url"]:
        raise error("VALIDATION_FAILED", "Provider 未配置 base_url", "PROVIDER-NO-BASE-URL")
    model = payload.model or provider["default_model"]
    if not model:
        raise error("VALIDATION_FAILED", "需要指定模型名或在 Provider 上设置默认模型", "PROVIDER-NO-MODEL")

    limit = provider["monthly_token_limit"]
    used = _month_tokens(session, provider_id)
    if limit is not None and used >= int(limit):
        raise AppError(
            "QUOTA_EXCEEDED",
            f"本月已使用 {used} tokens，达到配额 {limit}",
            429,
            "PROVIDER-QUOTA",
        )

    api_key = security.decrypt_secret(provider["api_key_cipher"]) if provider["api_key_cipher"] else None
    messages = [message.model_dump() for message in payload.messages]
    request_excerpt = " | ".join(f"{item['role']}: {item['content'][:120]}" for item in messages)
    started = time.perf_counter()
    try:
        result = chat_completion(
            provider["base_url"], api_key, model, messages, payload.temperature, payload.max_tokens
        )
    except AppError as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        _record(session, provider_id, user_id, model, "FAILED", 0, 0, 0, latency_ms, exc.message, request_excerpt)
        session.commit()  # 失败也要留痕，避免请求回滚时丢掉调用日志
        raise
    except httpx.HTTPError as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        _record(session, provider_id, user_id, model, "FAILED", 0, 0, 0, latency_ms, str(exc), request_excerpt)
        session.commit()
        raise error("SERVICE_UNAVAILABLE", f"模型调用失败：{exc}", "PROVIDER-UPSTREAM") from exc

    latency_ms = int((time.perf_counter() - started) * 1000)
    usage = result["usage"]
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
    prompt_tokens = prompt_tokens or max(0, total_tokens - completion_tokens)
    cost = round(
        prompt_tokens / 1000 * float(provider["cost_per_1k_prompt"] or 0)
        + completion_tokens / 1000 * float(provider["cost_per_1k_completion"] or 0),
        6,
    )
    invocation_id = _record(
        session,
        provider_id,
        user_id,
        model,
        "SUCCESS",
        prompt_tokens,
        completion_tokens,
        cost,
        latency_ms,
        None,
        request_excerpt,
    )
    return {
        "invocation_id": str(invocation_id),
        "provider_id": str(provider_id),
        "model": result["model"],
        "content": result["content"],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
        },
        "cost_usd": cost,
        "latency_ms": latency_ms,
        "month_tokens_used": used + total_tokens,
        "month_token_limit": int(limit) if limit is not None else None,
    }


def usage_summary(session: Session, user_id: uuid.UUID, provider_id: uuid.UUID, days: int = 30) -> dict[str, Any]:
    _provider(session, user_id, provider_id)
    row = session.execute(
        text(
            """
            SELECT count(*) AS calls,
                   count(*) FILTER (WHERE status = 'SUCCESS') AS success_calls,
                   count(*) FILTER (WHERE status = 'FAILED') AS failed_calls,
                   coalesce(sum(total_tokens), 0) AS total_tokens,
                   coalesce(sum(cost_usd), 0) AS total_cost,
                   coalesce(avg(latency_ms) FILTER (WHERE status = 'SUCCESS'), 0) AS avg_latency_ms
            FROM picko.provider_invocations
            WHERE provider_id = :p AND user_id = :u
              AND created_at >= now() - make_interval(days => :days)
            """
        ),
        {"p": str(provider_id), "u": str(user_id), "days": days},
    ).mappings().one()
    recent = session.execute(
        text(
            """
            SELECT invocation_id, model, status, prompt_tokens, completion_tokens, total_tokens,
                   cost_usd, latency_ms, error, created_at
            FROM picko.provider_invocations
            WHERE provider_id = :p AND user_id = :u
            ORDER BY created_at DESC
            LIMIT 20
            """
        ),
        {"p": str(provider_id), "u": str(user_id)},
    ).mappings().all()
    calls = int(row["calls"] or 0)
    success = int(row["success_calls"] or 0)
    return {
        "provider_id": str(provider_id),
        "days": days,
        "calls": calls,
        "success_calls": success,
        "failed_calls": int(row["failed_calls"] or 0),
        "success_rate": round(success / calls, 4) if calls else None,
        "total_tokens": int(row["total_tokens"] or 0),
        "total_cost_usd": float(row["total_cost"] or 0),
        "avg_latency_ms": round(float(row["avg_latency_ms"] or 0), 1),
        "month_tokens_used": _month_tokens(session, provider_id),
        "recent": [dict(item) for item in recent],
    }


def update_limits(session: Session, user_id: uuid.UUID, provider_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    _provider(session, user_id, provider_id)
    session.execute(
        text(
            """
            UPDATE picko.providers
            SET monthly_token_limit = :limit,
                cost_per_1k_prompt = :prompt,
                cost_per_1k_completion = :completion,
                default_model = coalesce(:model, default_model)
            WHERE provider_id = :p AND owner_user_id = :u
            """
        ),
        {
            "limit": payload.monthly_token_limit,
            "prompt": payload.cost_per_1k_prompt,
            "completion": payload.cost_per_1k_completion,
            "model": payload.default_model,
            "p": str(provider_id),
            "u": str(user_id),
        },
    )
    provider = _provider(session, user_id, provider_id)
    return {
        "provider_id": str(provider_id),
        "monthly_token_limit": provider["monthly_token_limit"],
        "cost_per_1k_prompt": float(provider["cost_per_1k_prompt"]) if provider["cost_per_1k_prompt"] else None,
        "cost_per_1k_completion": (
            float(provider["cost_per_1k_completion"]) if provider["cost_per_1k_completion"] else None
        ),
        "default_model": provider["default_model"],
    }


def route_invoke(session: Session, user_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    """P2.14 多 Provider 路由：按探活状态优先，失败自动切换下一个。"""
    rows = session.execute(
        text(
            """
            SELECT provider_id, name, last_probe_status
            FROM picko.providers
            WHERE owner_user_id = :u
              AND status = 'ACTIVE'
              AND lower(adapter) = ANY(:adapters)
            ORDER BY (last_probe_status = 'OK') DESC NULLS LAST, created_at
            """
        ),
        {"u": str(user_id), "adapters": list(SUPPORTED_ADAPTERS)},
    ).mappings().all()
    candidates = [dict(row) for row in rows]

    if payload.provider_ids:
        by_id = {str(item["provider_id"]): item for item in candidates}
        candidates = [by_id[str(pid)] for pid in payload.provider_ids if str(pid) in by_id]
        if not candidates:
            raise error("VALIDATION_FAILED", "指定的 Provider 均不可用", "PROVIDER-ROUTE-EMPTY")

    if not candidates:
        raise error("SERVICE_UNAVAILABLE", "没有可用的 Provider", "PROVIDER-ALL-FAILED")

    attempts: list[dict[str, Any]] = []
    for candidate in candidates:
        try:
            result = invoke(session, user_id, candidate["provider_id"], payload)
        except AppError as exc:
            attempts.append(
                {
                    "provider_id": str(candidate["provider_id"]),
                    "name": candidate["name"],
                    "status": "FAILED",
                    "error": f"{exc.constraint or exc.error_code}：{exc.message}",
                }
            )
            continue
        attempts.append(
            {
                "provider_id": str(candidate["provider_id"]),
                "name": candidate["name"],
                "status": "SUCCESS",
                "error": None,
            }
        )
        result["routed"] = True
        result["chosen_provider_id"] = str(candidate["provider_id"])
        result["attempts"] = attempts
        return result

    raise AppError(
        "SERVICE_UNAVAILABLE",
        "所有 Provider 调用失败：" + "；".join(f"{item['name']}={item['error']}" for item in attempts),
        503,
        "PROVIDER-ALL-FAILED",
    )
