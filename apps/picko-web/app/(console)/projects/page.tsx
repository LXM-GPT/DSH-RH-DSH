"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Button, Card, Empty, Field, Input, SectionTitle, Select, Textarea } from "@/components/ui";

export default function ProjectsPage() {
  const projects = useAsync(() => api.projects(), []);
  const agents = useAsync(() => api.agents(), []);
  const router = useRouter();
  const [form, setForm] = useState({ name: "", goal: "", constraints: "", success_criteria: "", leader_agent_id: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const project = await api.createProject({
        ...form,
        leader_agent_id: form.leader_agent_id || null,
      });
      router.push(`/projects/${project.project_id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "创建失败");
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_400px]">
      <div className="space-y-4">
        <SectionTitle title="项目空间" desc="每个项目都有目标、约束、验收标准与 Leader" />
        {projects.data?.items.length === 0 && !projects.loading ? (
          <Empty title="暂无项目" hint="在右侧创建" />
        ) : null}
        <div className="grid gap-3 md:grid-cols-2">
          {projects.data?.items.map((project) => (
            <Link
              key={project.project_id}
              href={`/projects/${project.project_id}`}
              className="rounded-xl border border-slate-200 bg-white p-4 shadow-card transition hover:border-primary/50"
            >
              <div className="flex items-start justify-between gap-2">
                <h3 className="text-sm font-semibold text-ink">{project.name}</h3>
                <Badge tone={project.status === "ACTIVE" ? "success" : "warning"}>{project.status}</Badge>
              </div>
              <p className="mt-2 line-clamp-2 text-xs text-ink-soft">{project.goal}</p>
              <div className="mt-3 flex items-center justify-between text-[10px] text-ink-faint">
                <span>任务 {project.task_count}</span>
                <span>完成 {project.done_count}</span>
              </div>
            </Link>
          ))}
        </div>
      </div>

      <Card className="h-fit">
        <SectionTitle title="新建项目" desc="目标越清楚，Agent 拆解越稳定" />
        <form className="mt-4 space-y-3" onSubmit={create}>
          <Field label="项目名称">
            <Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required />
          </Field>
          <Field label="目标">
            <Textarea rows={3} value={form.goal} onChange={(e) => setForm({ ...form, goal: e.target.value })} required />
          </Field>
          <Field label="约束">
            <Input value={form.constraints} onChange={(e) => setForm({ ...form, constraints: e.target.value })} />
          </Field>
          <Field label="验收标准">
            <Input
              value={form.success_criteria}
              onChange={(e) => setForm({ ...form, success_criteria: e.target.value })}
            />
          </Field>
          <Field label="Leader Agent">
            <Select
              value={form.leader_agent_id}
              onChange={(e) => setForm({ ...form, leader_agent_id: e.target.value })}
            >
              <option value="">暂不指定</option>
              {agents.data?.items.map((agent) => (
                <option key={agent.agent_id} value={agent.agent_id}>
                  {agent.name}
                </option>
              ))}
            </Select>
          </Field>
          {error ? <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}
          <Button type="submit" className="w-full" disabled={busy}>
            创建项目
          </Button>
        </form>
      </Card>
    </div>
  );
}
