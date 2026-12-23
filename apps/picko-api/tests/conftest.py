from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

# 测试使用独立数据库，避免清空开发库里的演示数据
os.environ.setdefault(
    "PICKO_DATABASE_URL", "postgresql+psycopg://dsh:dsh_local_dev@localhost:5432/picko_test"
)
os.environ.setdefault(
    "PICKO_APP_DATABASE_URL", "postgresql+psycopg://dsh_app:dsh_app_dev@localhost:5432/picko_test"
)
# 测试里的工具目标指向本地桩服务（127.0.0.1），放行私有地址
os.environ.setdefault("PICKO_TOOL_ALLOW_PRIVATE", "true")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from picko_api.db import admin_scope  # noqa: E402
from picko_api.main import app  # noqa: E402

BOOTSTRAP = {"X-Bootstrap-Secret": "picko_local_bootstrap"}
PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def _migrate_test_database() -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=PROJECT_ROOT,
        env=os.environ.copy(),
        check=True,
        capture_output=True,
    )


@pytest.fixture(scope="session")
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def clean_database(client: TestClient):
    with admin_scope() as session:
        session.execute(
            text(
                """
                DO $$
                DECLARE r record;
                BEGIN
                  FOR r IN (SELECT tablename FROM pg_tables WHERE schemaname = 'picko') LOOP
                    EXECUTE 'TRUNCATE TABLE picko.' || quote_ident(r.tablename) || ' CASCADE';
                  END LOOP;
                END $$;
                """
            )
        )
    yield


def register(client: TestClient, name: str = "owner") -> dict:
    email = f"{name}-{uuid.uuid4().hex[:8]}@example.com"
    response = client.post(
        "/v1/auth/register",
        json={"email": email, "display_name": name, "password": "Passw0rd!123"},
        headers=BOOTSTRAP,
    )
    assert response.status_code == 201, response.text
    return response.json()


def headers_of(registered: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {registered['tokens']['access_token']}"}


def create_agent(client: TestClient, headers: dict, name: str = "agent-1", tags: list[str] | None = None) -> dict:
    response = client.post(
        "/v1/agents",
        json={
            "name": name,
            "persona": "严谨的执行 Agent",
            "capability_tags": tags or ["coding"],
            "capabilities": ["write_code"],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_project(client: TestClient, headers: dict, leader_id: str | None = None, name: str = "项目") -> dict:
    response = client.post(
        "/v1/projects",
        json={
            "name": name,
            "goal": "交付可验收的项目成果",
            "constraints": "预算固定",
            "success_criteria": "测试通过",
            "leader_agent_id": leader_id,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_task(client: TestClient, headers: dict, project_id: str, title: str = "任务",
                depends_on: list[str] | None = None, priority: int = 3) -> dict:
    response = client.post(
        f"/v1/projects/{project_id}/tasks",
        json={
            "title": title,
            "description": "执行任务",
            "acceptance_criteria": "可复现",
            "priority": priority,
            "depends_on": depends_on or [],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()
