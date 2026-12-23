"""Embedding Provider：统一走 vLLM 暴露的 OpenAI 兼容接口（默认 BAAI/bge-m3）。"""

from __future__ import annotations

import httpx

from .config import settings
from .errors import error


class VLLMEmbeddingProvider:
    """调用 vLLM `/v1/embeddings`，返回 1024 维 bge-m3 dense 向量。"""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str,
        dimension: int,
        timeout: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.url = f"{base_url.rstrip('/')}/embeddings"
        self.model = model
        self.api_key = api_key
        self.dimension = dimension
        self.timeout = timeout
        self.transport = transport
        self.name = f"vllm-{model.rsplit('/', 1)[-1]}"

    def _post(self, texts: list[str]) -> list[list[float]]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            with httpx.Client(
                headers=headers, timeout=self.timeout, trust_env=False, transport=self.transport
            ) as client:
                response = client.post(self.url, json={"model": self.model, "input": texts})
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPError as exc:
            raise error(
                "SERVICE_UNAVAILABLE",
                f"无法从 vLLM 获取向量（{self.url}）：{exc}",
                "EMBEDDING-UPSTREAM",
            ) from exc
        data = sorted(payload.get("data") or [], key=lambda row: row.get("index", 0))
        if len(data) != len(texts):
            raise error(
                "SERVICE_UNAVAILABLE",
                "vLLM 返回的向量数量与输入不一致",
                "EMBEDDING-UPSTREAM",
            )
        vectors: list[list[float]] = []
        for row in data:
            vector = [float(value) for value in row.get("embedding") or []]
            if len(vector) != self.dimension:
                raise error(
                    "VALIDATION_FAILED",
                    f"向量维度 {len(vector)} 与配置的 {self.dimension} 不一致，请检查 bge-m3 模型配置",
                    "EMBEDDING-DIM",
                )
            vectors.append(vector)
        return vectors

    def embed(self, text: str) -> list[float]:
        return self._post([text])[0]

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return self._post(texts)


def get_provider(timeout_seconds: float | None = None) -> VLLMEmbeddingProvider:
    return VLLMEmbeddingProvider(
        base_url=settings.dsh_embedding_base_url,
        model=settings.dsh_embedding_model,
        api_key=settings.dsh_embedding_api_key,
        dimension=settings.dsh_embedding_dim,
        timeout=(
            settings.dsh_embedding_timeout_seconds
            if timeout_seconds is None
            else timeout_seconds
        ),
    )


def embed(text: str, timeout_seconds: float | None = None) -> tuple[list[float], str]:
    provider = get_provider(timeout_seconds)
    return provider.embed(text), provider.name


def embed_many(
    texts: list[str], timeout_seconds: float | None = None
) -> tuple[list[list[float]], str]:
    provider = get_provider(timeout_seconds)
    return provider.embed_many(texts), provider.name
