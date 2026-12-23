"""D6 检索路由。"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ... import embedding
from ...config import settings
from ...deps import CurrentPrincipal, authenticate
from ...errors import AppError
from ...schemas import AskRequest, DocumentProjectRequest, SearchRequest
from ...services import answering, retrieval
from .deps import db, parse_uuid

router = APIRouter(prefix="/v1/retrieval", tags=["retrieval"])


@router.post("/documents", status_code=201)
def project_document(
    payload: DocumentProjectRequest,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return retrieval.project_object(session, principal.principal_id, payload.object_id, payload.version_no)


@router.post("/spaces/{space_id}/rebuild")
def rebuild_space(
    space_id: str,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return retrieval.rebuild_space_embeddings(session, principal.principal_id, parse_uuid(space_id))


@router.get("/embedding")
def embedding_status(
    probe: bool = False,
    _: CurrentPrincipal = Depends(authenticate),
) -> dict[str, Any]:
    """返回向量服务配置；probe=true 时实际发起一次小请求验证连通性。"""
    provider = embedding.get_provider()
    payload: dict[str, Any] = {
        "provider": "vllm",
        "name": provider.name,
        "model": settings.dsh_embedding_model,
        "dimension": settings.dsh_embedding_dim,
        "base_url": settings.dsh_embedding_base_url,
        "probed": probe,
        "ok": None,
        "latency_ms": None,
        "error": None,
    }
    if probe:
        started = time.perf_counter()
        try:
            vector = provider.embed("dsh embedding health probe")
            payload["ok"] = True
            payload["vector_dim"] = len(vector)
        except AppError as exc:
            payload["ok"] = False
            payload["error"] = f"{exc.constraint or exc.error_code}：{exc.message}"
        payload["latency_ms"] = int((time.perf_counter() - started) * 1000)
    return payload


@router.post("/search")
def search(
    payload: SearchRequest,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return retrieval.search(session, principal.principal_id, payload)


@router.post("/ask")
def ask(
    payload: AskRequest,
    principal: CurrentPrincipal = Depends(authenticate),
    session: Session = Depends(db),
) -> dict[str, Any]:
    return answering.answer(session, principal.principal_id, payload)
