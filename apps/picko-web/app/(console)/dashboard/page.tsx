"use client";

import Link from "next/link";
import { api } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Card, Empty, SectionTitle } from "@/components/ui";

export default function DashboardPage() {
  const projects = useAsync(() => api.projects(), []);
  const agents = useAsync(() => api.agents(), []);

  const totalTasks = projects.data?.items.reduce((sum, item) => sum + Number(item.task_count ?? 0), 0) ?? 0;
  const doneTasks = projects.data?.items.reduce((sum, item) => sum + Number(item.done_count ?? 0), 0) ?? 0;

  return (
    <div className="space-y-6">
      <SectionTitle
        title="项目总览"
        desc="项目、任务与 Agent 的当前运行状态"
        action={
          <Link href="/projects" className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-white hover:bg-primary-strong">
            新建项目
          </Link>
        }
      />

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="项目" value={projects.data?.items.length ?? 0} />
        <Stat label="任务总数" value={totalTasks} />
        <Stat label="已完成" value={doneTasks} hint={totalTasks ? `完成率 ${Math.round((doneTasks / totalTasks) * 100)}%` : "—"} />
        <Stat label="Agent" value={agents.data?.items.length ?? 0} />
      </div>

      <Card>
        <SectionTitle title="最近项目" desc="点击进入项目工作台" />
        <div className="mt-4 space-y-2">
          {projects.data?.items.length === 0 && !projects.loading ? (
            <Empty title="还没有项目" hint="前往项目空间创建第一个协作项目" />
          ) : null}
          {projects.data?.items.map((project) => (
            <Link
              key={project.project_id}
              href={`/projects/${project.project_id}`}
              className="flex items-center justify-between gap-4 rounded-lg border border-slate-100 px-4 py-3 transition hover:border-primary/40"
            >
              <div className="min-w-0">
                <p className="truncate text-sm font-medium text-ink">{project.name}</p>
                <p className="mt-0.5 line-clamp-1 text-xs text-ink-soft">{project.goal}</p>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <Badge tone={project.status === "ACTIVE" ? "success" : "warning"}>{project.status}</Badge>
                <span className="text-xs text-ink-faint">
                  {project.done_count}/{project.task_count}
                </span>
              </div>
            </Link>
          ))}
        </div>
      </Card>
    </div>
  );
}

function Stat({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <Card>
      <p className="text-xs text-ink-soft">{label}</p>
      <p className="mt-2 text-2xl font-semibold text-ink">{value}</p>
      {hint ? <p className="mt-1 text-xs text-ink-faint">{hint}</p> : null}
    </Card>
  );
}
