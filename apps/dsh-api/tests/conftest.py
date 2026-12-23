from __future__ import annotations

import hashlib
import math
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

# 测试使用独立数据库，避免清空开发库里的演示数据
os.environ.setdefault(
    "DSH_DATABASE_URL", "postgresql+psycopg://dsh:dsh_local_dev@localhost:5432/dsh_test"
)
os.environ.setdefault(
    "DSH_APP_DATABASE_URL", "postgresql+psycopg://dsh_app:dsh_app_dev@localhost:5432/dsh_test"
)
# 测试进程不启动后台到期归档巡检，避免干扰用例
os.environ.setdefault("DSH_LIFECYCLE_INTERVAL_SECONDS", "0")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from dsh_api import embedding  # noqa: E402
from dsh_api.db import admin_scope  # noqa: E402
from dsh_api.main import app  # noqa: E402

BOOTSTRAP = {"X-Bootstrap-Secret": "dsh_local_bootstrap"}
PROJECT_ROOT = Path(__file__).resolve().parents[1]

_TOKEN = re.compile(r"[\w\u4e00-\u9fff]+", re.UNICODE)


class _DeterministicEmbeddingProvider:
    """测试替身：不发起网络请求，返回确定性的 1024 维向量。"""

    name = "test-bge-m3-1024"

    def __init__(self, dimension: int = 1024) -> None:
        self.dimension = dimension

    def embed(self, text: str) -> list[float]:
        return self.embed_many([text])[0]

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(item) for item in texts]

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        tokens = _TOKEN.findall(text.lower()) or [text[:32] or "empty"]
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]


@pytest.fixture(autouse=True)
def deterministic_embeddings(monkeypatch: pytest.MonkeyPatch) -> None:
    """生产代码只保留 vLLM；自动化测试注入确定性向量替身。"""
    provider = _DeterministicEmbeddingProvider()
    monkeypatch.setattr(embedding, "get_provider", lambda timeout_seconds=None: provider)



@pytest.fixture(scope="session", autouse=True)
def _migrate_test_database() -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=PROJECT_ROOT,
        env=os.environ.copy(),
        check=True,
        capture_output=True,
    )


def _truncate_all() -> None:
    with admin_scope() as session:
        session.execute(
            text(
                """
                DO $$
                DECLARE r record;
                BEGIN
                  FOR r IN (SELECT tablename FROM pg_tables WHERE schemaname = 'dsh') LOOP
                    EXECUTE 'TRUNCATE TABLE dsh.' || quote_ident(r.tablename) || ' CASCADE';
                  END LOOP;
                END $$;
                """
            )
        )


@pytest.fixture(scope="session")
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def clean_database(client: TestClient):
    _truncate_all()
    yield


def register(client: TestClient, name: str, password: str = "Passw0rd!123") -> dict:
    response = client.post(
        "/v1/auth/register",
        json={"principal_type": "HUMAN", "display_name": name, "password": password},
        headers=BOOTSTRAP,
    )
    assert response.status_code == 201, response.text
    return response.json()


def auth_headers(tokens: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['tokens']['access_token']}"}


def create_space(client: TestClient, headers: dict, name: str = "私人空间", space_type: str = "PRIVATE") -> dict:
    response = client.post(
        "/v1/spaces", json={"space_type": space_type, "name": name}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_object(client: TestClient, headers: dict, space_id: str, title: str = "记忆") -> dict:
    response = client.post(
        "/v1/objects",
        json={
            "space_id": space_id,
            "object_type": "FACT",
            "title": title,
            "content": {"text": f"{title}：DSH-RH 的记忆内容"},
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def unique_name(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"
