"""D6 记忆问答：检索召回 + vLLM 生成回答；模型不可用时降级为证据列表。"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

import httpx
from sqlalchemy.orm import Session

from ..config import settings
from ..errors import AppError, error
from ..schemas import SearchRequest
from . import common, retrieval

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "你是 DSH 记忆基础设施的问答助手。只依据给定的记忆片段回答，"
    "不要编造未出现在片段中的事实。若片段不足以回答，请明确说明缺少什么信息。"
    "回答使用简体中文，先给结论，再给依据（引用片段编号）。"
)


def chat_completion(messages: list[dict[str, str]]) -> str:
    """调用 vLLM OpenAI 兼容 `/chat/completions`，失败时抛出统一错误。"""
    url = f"{settings.dsh_chat_base_url.rstrip('/')}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if settings.dsh_chat_api_key:
        headers["Authorization"] = f"Bearer {settings.dsh_chat_api_key}"
    try:
        with httpx.Client(timeout=settings.dsh_chat_timeout_seconds, trust_env=False) as client:
            response = client.post(
                url,
                headers=headers,
                json={
                    "model": settings.dsh_chat_model,
                    "messages": messages,
                    "temperature": 0.2,
                    "max_tokens": 800,
                },
            )
            response.raise_for_status()
            payload = response.json()
    except httpx.HTTPError as exc:
        raise error(
            "SERVICE_UNAVAILABLE",
            f"无法从 vLLM 获取回答（{url}）：{exc}",
            "CHAT-UPSTREAM",
        ) from exc
    choices = payload.get("choices") or []
    content = ((choices[0].get("message") or {}).get("content") if choices else "") or ""
    if not content.strip():
        raise error("SERVICE_UNAVAILABLE", "vLLM 未返回回答内容", "CHAT-UPSTREAM")
    return content.strip()


def answer(session: Session, actor: uuid.UUID, payload: Any) -> dict[str, Any]:
    started = time.perf_counter()
    search_payload = SearchRequest(
        query=payload.question,
        space_id=payload.space_id,
        object_type=payload.object_type,
        limit=payload.limit,
        mode=payload.mode,
    )
    hits = []
    retrieval_degraded: str | None = None
    try:
        search_result = retrieval.search(session, actor, search_payload)
        hits = search_result["items"]
        if search_result.get("degraded"):
            retrieval_degraded = "EMBEDDING-UPSTREAM：向量服务不可用，已降级为关键词检索"
    except AppError as exc:
        if exc.constraint != "EMBEDDING-UPSTREAM" and exc.error_code != "SERVICE_UNAVAILABLE":
            raise
        # 向量服务不可用时仍要给出可用证据：退化为关键词检索而不是整体失败
        retrieval_degraded = "EMBEDDING-UPSTREAM：向量服务不可用，已降级为关键词检索"
        fallback = search_payload.model_copy(update={"mode": "KEYWORD"})
        hits = retrieval.search(session, actor, fallback)["items"]
    citations = [
        {
            "object_id": hit["object_id"],
            "title": hit["title"],
            "object_type": hit["object_type"],
            "space_id": hit["space_id"],
            "score": hit["score"],
            "snippet": hit["snippet"],
        }
        for hit in hits
    ]

    if not hits:
        took_ms = int((time.perf_counter() - started) * 1000)
        common.audit(session, "retrieval.answered", actor, "QUERY", None,
                     {"question_hash": common.content_hash(payload.question),
                      "question_length": len(payload.question), "status": "NO_CONTEXT", "citations": 0})
        return {
            "question": payload.question,
            "answer": None,
            "status": "NO_CONTEXT",
            "degraded": False,
            "degraded_reason": None,
            "retrieval_degraded": retrieval_degraded,
            "citations": [],
            "model": settings.dsh_chat_model,
            "took_ms": took_ms,
        }

    context = "\n\n".join(
        f"[{index}] {hit['title']}（{hit['object_type']}）\n{hit['snippet']}"
        for index, hit in enumerate(hits, start=1)
    )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"记忆片段：\n{context}\n\n问题：{payload.question}"},
    ]

    generated: str | None = None
    degraded_reason: str | None = None
    try:
        generated = chat_completion(messages)
    except AppError as exc:
        degraded_reason = f"{exc.constraint or exc.error_code}：{exc.message}"
    except Exception as exc:  # noqa: BLE001 - 生成失败必须降级而不是让检索结果一起失败
        logger.warning("ask.degraded: %s", exc)
        degraded_reason = f"CHAT-UPSTREAM：{exc}"

    took_ms = int((time.perf_counter() - started) * 1000)
    status = "ANSWERED" if generated else "DEGRADED"
    common.audit(session, "retrieval.answered", actor, "QUERY", None,
                 {"question_hash": common.content_hash(payload.question),
                  "question_length": len(payload.question), "status": status, "citations": len(citations)})
    return {
        "question": payload.question,
        "answer": generated,
        "status": status,
        "degraded": generated is None,
        "degraded_reason": degraded_reason,
        "retrieval_degraded": retrieval_degraded,
        "citations": citations,
        "model": settings.dsh_chat_model,
        "took_ms": took_ms,
    }
