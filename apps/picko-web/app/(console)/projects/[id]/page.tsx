"use client";

import { useState } from "react";
import { useParams } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Button, Card, Empty, Field, Input, SectionTitle, Select, Textarea } from "@/components/ui";

const TABS = ["任务", "编排", "治理", "成果", "监控"] as const;
type Tab = (typeof TABS)[number];

const NEXT_STATUS: Record<string, string | null> = {
  BACKLOG: "READY",
  READY: "IN_PROGRESS",
  ASSIGNED: "IN_PROGRESS",
  IN_PROGRESS: "REVIEW",
  REVIEW: "DONE",
  DONE: null,
  FAILED: "READY",
  CANCELLED: null,
};

export default function ProjectDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [tab, setTab] = useState<Tab>("任务");
  const project = useAsync(() => api.project(id), [id]);
  const tasks = useAsync(() => api.tasks(id), [id]);
  const decisions = useAsync(() => api.decisions(id), [id]);
  const approvals = useAsync(() => api.approvals(id), [id]);
  const artifacts = useAsync(() => api.artifacts(id), [id]);
  const monitor = useAsync(() => api.monitor(id), [id]);
  const agents = useAsync(() => api.agents(), []);

  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [taskForm, setTaskForm] = useState({ title: "", priority: 3 });
  const [decisionForm, setDecisionForm] = useState({ topic: "", proposal: "", risk_level: "LOW" });
  const [artifactForm, setArtifactForm] = useState({ title: "", kind: "DOCUMENT", uri: "workspace://" });
  const [plan, setPlan] = useState<any>(null);
  const [pushResult, setPushResult] = useState<any>(null);

  const guard = async (fn: () => Promise<unknown>, ok: string) => {
    setError(null);
    setMessage(null);
    try {
      await fn();
      setMessage(ok);
      await Promise.all([tasks.reload(), decisions.reload(), approvals.reload(), artifacts.reload(), monitor.reload()]);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message}（${err.code}）` : "操作失败");
    }
  };

  if (project.loading) return <p className="text-sm text-ink-soft">加载中…</p>;
  if (project.error || !project.data) return <Empty title="无法访问项目" hint={project.error ?? undefined} />;

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold text-ink">{project.data?.name}</h1>
        <p className="mt-1 text-sm text-ink-soft">{project.data?.goal}</p>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
          <Badge tone={project.data?.status === "ACTIVE" ? "success" : "warning"}>{project.data?.status}</Badge>
          {project.data?.constraints ? <span className="text-ink-faint">约束：{project.data?.constraints}</span> : null}
          {project.data?.success_criteria ? (
            <span className="text-ink-faint">验收：{project.data?.success_criteria}</span>
          ) : null}
        </div>
      </div>

      {message ? <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">{message}</p> : null}
      {error ? <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}

      <div className="flex gap-1 rounded-lg bg-slate-100 p-1">
        {TABS.map((item) => (
          <button
            key={item}
            onClick={() => setTab(item)}
            className={`flex-1 rounded-md px-3 py-1.5 text-xs font-medium transition ${
              tab === item ? "bg-white text-ink shadow-sm" : "text-ink-soft"
            }`}
          >
            {item}
          </button>
        ))}
      </div>

      {tab === "任务" ? (
        <div className="grid gap-4 xl:grid-cols-[1fr_320px]">
          <Card>
            <SectionTitle title="任务列表" desc="状态机：BACKLOG → READY → IN_PROGRESS → REVIEW → DONE" />
            <div className="mt-4 space-y-2">
              {tasks.data?.items.length === 0 ? <Empty title="还没有任务" /> : null}
              {tasks.data?.items.map((task) => (
                <div key={task.task_id} className="rounded-lg border border-slate-100 px-3 py-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate text-sm text-ink">{task.title}</p>
                      <p className="mt-0.5 text-[10px] text-ink-faint">
                        P{task.priority} · 依赖 {task.depends_on?.length ?? 0} · {task.assignee_kind ?? "未分配"}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <Badge tone={task.status === "DONE" ? "success" : task.status === "FAILED" ? "danger" : "info"}>
                        {task.status}
                      </Badge>
                      {NEXT_STATUS[task.status] ? (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() =>
                            guard(
                              () => api.updateTask(task.task_id, { status: NEXT_STATUS[task.status] }),
                              `任务已推进到 ${NEXT_STATUS[task.status]}`,
                            )
                          }
                        >
                          推进
                        </Button>
                      ) : null}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </Card>

          <Card className="h-fit">
            <SectionTitle title="新建任务" />
            <form
              className="mt-3 space-y-3"
              onSubmit={(event) => {
                event.preventDefault();
                guard(async () => {
                  await api.createTask(id, { title: taskForm.title, priority: taskForm.priority });
                  setTaskForm({ ...taskForm, title: "" });
                }, "任务已创建");
              }}
            >
              <Field label="标题">
                <Input
                  value={taskForm.title}
                  onChange={(e) => setTaskForm({ ...taskForm, title: e.target.value })}
                  required
                />
              </Field>
              <Field label="优先级">
                <Select
                  value={taskForm.priority}
                  onChange={(e) => setTaskForm({ ...taskForm, priority: Number(e.target.value) })}
                >
                  {[5, 4, 3, 2, 1].map((value) => (
                    <option key={value} value={value}>
                      P{value}
                    </option>
                  ))}
                </Select>
              </Field>
              <Button type="submit" className="w-full">
                创建任务
              </Button>
            </form>
          </Card>
        </div>
      ) : null}

      {tab === "编排" ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <SectionTitle title="依赖编排计划" desc="按依赖拓扑生成执行波次" />
            <div className="mt-3 flex gap-2">
              <Button
                variant="secondary"
                onClick={async () => {
                  try {
                    setPlan(await api.plan(id));
                  } catch (err) {
                    setError(err instanceof ApiError ? err.message : "生成计划失败");
                  }
                }}
              >
                生成计划
              </Button>
              <Button
                onClick={() =>
                  guard(async () => {
                    const result = await api.dispatch(id);
                    setPlan((prev: any) => ({ ...(prev ?? {}), dispatch: result }));
                  }, "已派发就绪任务")
                }
              >
                派发就绪任务
              </Button>
              <Button
                variant="secondary"
                onClick={() =>
                  guard(async () => {
                    const run = await api.runOrchestration(id);
                    setPlan((prev: any) => ({ ...(prev ?? {}), run }));
                  }, "编排闭环已执行")
                }
              >
                一键编排
              </Button>
            </div>
            {plan ? (
              <div className="mt-4 space-y-2 text-xs">
                {plan.run ? (
                  <div className="rounded-lg bg-emerald-50 px-3 py-2 text-emerald-700">
                    执行 {plan.run.rounds_executed} 轮，共派发 {plan.run.assigned_total} 个任务
                    {plan.run.rounds?.[plan.run.rounds.length - 1]?.stopped
                      ? ` · 终止原因 ${plan.run.rounds[plan.run.rounds.length - 1].stopped}`
                      : ""}
                  </div>
                ) : null}
                {plan.waves?.map((wave: string[], index: number) => (
                  <div key={index} className="rounded-lg bg-slate-50 px-3 py-2">
                    <p className="text-ink-soft">第 {index + 1} 波 · {wave.length} 个任务</p>
                    <p className="mt-1 font-mono text-[10px] text-ink-faint">{wave.join(", ")}</p>
                  </div>
                ))}
                {plan.dispatch ? (
                  <div className="rounded-lg bg-emerald-50 px-3 py-2 text-emerald-700">
                    已派发 {plan.dispatch.assignments?.length ?? 0} 个任务
                  </div>
                ) : null}
                {plan.blocked?.length ? (
                  <div className="rounded-lg bg-amber-50 px-3 py-2 text-amber-700">
                    检测到依赖环：{plan.blocked.join(", ")}
                  </div>
                ) : null}
              </div>
            ) : null}
          </Card>

          <Card>
            <SectionTitle title="项目成员" />
            <div className="mt-3 space-y-2">
              {project.data?.members?.map((member: any) => (
                <div
                  key={`${member.member_kind}-${member.member_id}`}
                  className="flex items-center justify-between rounded-lg border border-slate-100 px-3 py-2 text-xs"
                >
                  <span className="font-mono text-[10px] text-ink-faint">{String(member.member_id).slice(0, 8)}…</span>
                  <span className="flex items-center gap-2">
                    <Badge>{member.member_kind}</Badge>
                    <Badge tone="info">{member.role}</Badge>
                  </span>
                </div>
              ))}
            </div>
          </Card>
        </div>
      ) : null}

      {tab === "治理" ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <SectionTitle title="Leader 决策" desc="LOW 自主执行 · MEDIUM 需评审 · HIGH 需用户审批" />
            <form
              className="mt-3 space-y-3"
              onSubmit={(event) => {
                event.preventDefault();
                guard(async () => {
                  await api.createDecision(id, decisionForm);
                  setDecisionForm({ topic: "", proposal: "", risk_level: "LOW" });
                }, "决策已提交");
              }}
            >
              <Field label="议题">
                <Input
                  value={decisionForm.topic}
                  onChange={(e) => setDecisionForm({ ...decisionForm, topic: e.target.value })}
                  required
                />
              </Field>
              <Field label="方案">
                <Textarea
                  rows={3}
                  value={decisionForm.proposal}
                  onChange={(e) => setDecisionForm({ ...decisionForm, proposal: e.target.value })}
                  required
                />
              </Field>
              <Field label="风险等级">
                <Select
                  value={decisionForm.risk_level}
                  onChange={(e) => setDecisionForm({ ...decisionForm, risk_level: e.target.value })}
                >
                  <option value="LOW">LOW</option>
                  <option value="MEDIUM">MEDIUM</option>
                  <option value="HIGH">HIGH</option>
                </Select>
              </Field>
              <Button type="submit" className="w-full">
                提交决策
              </Button>
            </form>

            <div className="mt-4 space-y-2">
              {decisions.data?.items.map((decision) => (
                <div key={decision.decision_id} className="rounded-lg border border-slate-100 px-3 py-2 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-ink">{decision.topic}</span>
                    <Badge tone={decision.status === "APPROVED" ? "success" : decision.status === "REJECTED" ? "danger" : "warning"}>
                      {decision.status}
                    </Badge>
                  </div>
                  <p className="mt-1 text-ink-soft">{decision.proposal}</p>
                </div>
              ))}
            </div>
          </Card>

          <div className="space-y-4">
            <Card>
              <SectionTitle title="待审批" />
              <div className="mt-3 space-y-2">
                {approvals.data?.items.filter((item) => item.status === "PENDING").length === 0 ? (
                  <p className="text-xs text-ink-faint">没有待审批项</p>
                ) : null}
                {approvals.data?.items
                  .filter((item) => item.status === "PENDING")
                  .map((approval) => (
                    <div key={approval.approval_id} className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs">
                      <p className="text-ink">{approval.reason}</p>
                      <div className="mt-2 flex gap-2">
                        <Button
                          size="sm"
                          onClick={() =>
                            guard(() => api.resolveApproval(approval.approval_id, { approve: true }), "已批准")
                          }
                        >
                          批准
                        </Button>
                        <Button
                          size="sm"
                          variant="danger"
                          onClick={() =>
                            guard(() => api.resolveApproval(approval.approval_id, { approve: false }), "已驳回")
                          }
                        >
                          驳回
                        </Button>
                      </div>
                    </div>
                  ))}
              </div>
            </Card>

            <Card>
              <SectionTitle title="DSH 记忆" desc="把项目经验写回 DSH（未配置时降级）" />
              <Button
                variant="secondary"
                className="mt-3"
                onClick={async () => {
                  try {
                    setPushResult(
                      await api.pushMemory(id, {
                        agent_id: agents.data?.items[0]?.agent_id,
                        title: `${project.data?.name ?? "项目"} · 项目经验`,
                        content: `项目 ${project.data?.name ?? ""} 已完成阶段性交付，验收标准：${project.data?.success_criteria ?? "未填写"}`,
                      }),
                    );
                  } catch (err) {
                    setError(err instanceof ApiError ? err.message : "推送失败");
                  }
                }}
              >
                推送项目记忆
              </Button>
              {pushResult ? (
                <pre className="mt-2 rounded bg-slate-50 p-2 text-[10px] text-ink-soft">
                  {JSON.stringify(pushResult, null, 2)}
                </pre>
              ) : null}
            </Card>
          </div>
        </div>
      ) : null}

      {tab === "成果" ? (
        <div className="grid gap-4 xl:grid-cols-[1fr_320px]">
          <Card>
            <SectionTitle title="成果列表" />
            <div className="mt-3 space-y-2">
              {artifacts.data?.items.length === 0 ? <Empty title="还没有成果" /> : null}
              {artifacts.data?.items.map((artifact) => (
                <div key={artifact.artifact_id} className="rounded-lg border border-slate-100 px-3 py-2 text-xs">
                  <div className="flex items-center justify-between">
                    <div>
                      <p className="text-sm text-ink">{artifact.title}</p>
                      <p className="mt-0.5 break-all text-[10px] text-ink-faint">{artifact.uri}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <Badge tone={artifact.status === "ACCEPTED" ? "success" : "warning"}>{artifact.status}</Badge>
                      {artifact.status !== "ACCEPTED" ? (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() =>
                            guard(
                              () =>
                                api.reviewArtifact(artifact.artifact_id, {
                                  reviewer_kind: "USER",
                                  reviewer_id: project.data?.owner_user_id,
                                  verdict: "ACCEPT",
                                }),
                              "成果已验收",
                            )
                          }
                        >
                          验收
                        </Button>
                      ) : null}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </Card>

          <Card className="h-fit">
            <SectionTitle title="提交成果" />
            <form
              className="mt-3 space-y-3"
              onSubmit={(event) => {
                event.preventDefault();
                guard(async () => {
                  await api.createArtifact(id, {
                    ...artifactForm,
                    submitted_by_kind: "USER",
                    submitted_by_id: project.data?.owner_user_id,
                  });
                  setArtifactForm({ ...artifactForm, title: "", uri: "workspace://" });
                }, "成果已提交");
              }}
            >
              <Field label="标题">
                <Input
                  value={artifactForm.title}
                  onChange={(e) => setArtifactForm({ ...artifactForm, title: e.target.value })}
                  required
                />
              </Field>
              <Field label="类型">
                <Select
                  value={artifactForm.kind}
                  onChange={(e) => setArtifactForm({ ...artifactForm, kind: e.target.value })}
                >
                  {["CODE", "DOCUMENT", "DESIGN", "DATASET", "REPORT", "OTHER"].map((kind) => (
                    <option key={kind} value={kind}>
                      {kind}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="地址">
                <Input
                  value={artifactForm.uri}
                  onChange={(e) => setArtifactForm({ ...artifactForm, uri: e.target.value })}
                  required
                />
              </Field>
              <Button type="submit" className="w-full">
                提交
              </Button>
            </form>
          </Card>
        </div>
      ) : null}

      {tab === "监控" ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <SectionTitle title="Agent 负载" />
            <div className="mt-3 space-y-2 text-xs">
              {monitor.data?.agents?.map((agent: any) => (
                <div key={agent.agent_id} className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2">
                  <span className="text-ink">{agent.name}</span>
                  <span className="text-ink-soft">
                    进行中 {agent.active_tasks} · 成功 {agent.success_count} · 失败 {agent.failure_count}
                  </span>
                </div>
              ))}
              {monitor.data?.agents?.length === 0 ? <p className="text-ink-faint">没有 Agent 成员</p> : null}
            </div>
          </Card>

          <Card>
            <SectionTitle title="执行事件" />
            <div className="mt-3 max-h-80 space-y-1 overflow-auto text-xs">
              {monitor.data?.events?.map((event: any) => (
                <div key={event.event_id} className="flex items-center justify-between rounded px-2 py-1 hover:bg-slate-50">
                  <span className="text-ink-soft">{event.event_type}</span>
                  <span className="text-[10px] text-ink-faint">
                    {new Date(event.created_at).toLocaleTimeString("zh-CN")}
                  </span>
                </div>
              ))}
            </div>
          </Card>
        </div>
      ) : null}
    </div>
  );
}
