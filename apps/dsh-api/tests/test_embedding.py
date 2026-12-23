"""vLLM Embedding Provider 单测：用 MockTransport 校验请求合同与错误映射。"""

from __future__ import annotations

import json

import httpx
import pytest

from dsh_api.embedding import VLLMEmbeddingProvider
from dsh_api.errors import AppError


def _provider(handler, dimension: int = 4) -> VLLMEmbeddingProvider:
    return VLLMEmbeddingProvider(
        base_url="http://vllm.local:8000/v1",
        model="BAAI/bge-m3",
        api_key="secret-key",
        dimension=dimension,
        timeout=5.0,
        transport=httpx.MockTransport(handler),
    )


def test_embed_many_batches_and_parses_openai_payload() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "object": "list",
                "model": "BAAI/bge-m3",
                "data": [
                    {"object": "embedding", "index": 1, "embedding": [0.2] * 4},
                    {"object": "embedding", "index": 0, "embedding": [0.1] * 4},
                ],
            },
        )

    provider = _provider(handler)
    vectors = provider.embed_many(["第一段", "第二段"])

    assert captured["url"] == "http://vllm.local:8000/v1/embeddings"
    assert captured["auth"] == "Bearer secret-key"
    assert captured["body"]["model"] == "BAAI/bge-m3"
    assert captured["body"]["input"] == ["第一段", "第二段"]
    assert vectors == [[0.1] * 4, [0.2] * 4]
    assert provider.name == "vllm-bge-m3"


def test_dimension_mismatch_raises_validation_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1] * 8}]})

    provider = _provider(handler, dimension=4)

    with pytest.raises(AppError) as excinfo:
        provider.embed("短文本")

    assert excinfo.value.error_code == "VALIDATION_FAILED"
    assert excinfo.value.constraint == "EMBEDDING-DIM"


def test_upstream_failure_maps_to_service_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "model not loaded"})

    provider = _provider(handler)

    with pytest.raises(AppError) as excinfo:
        provider.embed("短文本")

    assert excinfo.value.error_code == "SERVICE_UNAVAILABLE"
    assert excinfo.value.constraint == "EMBEDDING-UPSTREAM"
