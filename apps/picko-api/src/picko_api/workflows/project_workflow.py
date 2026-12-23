"""Temporal 工作流：项目任务推进（长流程、可恢复）。

该模块只定义工作流与活动契约；真正执行需要启动 temporal worker。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

try:
    from temporalio import activity, workflow
except Exception:  # pragma: no cover - 未安装 temporalio 时保持可导入
    activity = None
    workflow = None


@dataclass
class ProjectRunInput:
    project_id: str
    max_rounds: int = 5


@dataclass
class ProjectRunResult:
    project_id: str
    rounds: int
    completed: bool


if workflow is not None:

    @activity.defn(name="dispatch_ready_tasks")
    async def dispatch_ready_tasks(project_id: str) -> int:
        """由 worker 注入真实派发逻辑，返回本轮派发数量。"""
        return 0

    @workflow.defn(name="ProjectOrchestrationWorkflow")
    class ProjectOrchestrationWorkflow:
        @workflow.run
        async def run(self, data: ProjectRunInput) -> ProjectRunResult:
            rounds = 0
            completed = False
            for _ in range(data.max_rounds):
                dispatched = await workflow.execute_activity(
                    dispatch_ready_tasks,
                    data.project_id,
                    start_to_close_timeout=timedelta(seconds=30),
                )
                rounds += 1
                if dispatched == 0:
                    completed = True
                    break
                await workflow.sleep(timedelta(seconds=1))
            return ProjectRunResult(project_id=data.project_id, rounds=rounds, completed=completed)

else:  # pragma: no cover
    ProjectOrchestrationWorkflow = None  # type: ignore[assignment]
