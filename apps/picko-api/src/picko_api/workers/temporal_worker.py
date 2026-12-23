"""Temporal worker：把 ProjectOrchestrationWorkflow 接到真实的编排服务。

启动：
    python -m picko_api.workers.temporal_worker
需要 Temporal 服务可达（默认 localhost:7233）。
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from sqlalchemy import text

from ..config import settings
from ..db import session_scope
from ..services import projects
from ..workflows.project_workflow import ProjectOrchestrationWorkflow, ProjectRunInput, workflow

if workflow is not None:
    from temporalio import activity
    from temporalio.client import Client
    from temporalio.worker import Worker

    @activity.defn(name="dispatch_ready_tasks")
    async def dispatch_ready_tasks(project_id: str) -> int:
        """每轮把就绪任务派发给项目内 Agent，返回本轮派发数量。"""
        with session_scope() as session:
            owner = session.execute(
                text("SELECT owner_user_id FROM picko.projects WHERE project_id = :p"),
                {"p": project_id},
            ).scalar_one_or_none()
            if owner is None:
                return 0
            result = projects.dispatch(session, owner, uuid.UUID(project_id))
            return len(result["assignments"])

    async def main() -> None:
        client = await Client.connect(settings.temporal_host, namespace=settings.temporal_namespace)
        worker = Worker(
            client,
            task_queue=settings.temporal_task_queue,
            workflows=[ProjectOrchestrationWorkflow],
            activities=[dispatch_ready_tasks],
        )
        await worker.run()

    def start(project_id: str, max_rounds: int = 5) -> Any:
        async def _run() -> Any:
            client = await Client.connect(settings.temporal_host, namespace=settings.temporal_namespace)
            return await client.execute_workflow(
                ProjectOrchestrationWorkflow.run,
                ProjectRunInput(project_id=project_id, max_rounds=max_rounds),
                id=f"project-{project_id}",
                task_queue=settings.temporal_task_queue,
            )

        return asyncio.run(_run())

else:  # pragma: no cover - 未安装 temporalio 时只保留降级入口

    def start(project_id: str, max_rounds: int = 5) -> Any:
        raise RuntimeError("未安装 temporalio，请在 picko-api 中安装后重试")


if __name__ == "__main__":
    asyncio.run(main())
