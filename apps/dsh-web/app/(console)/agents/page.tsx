"use client";

import { useState } from "react";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Button, Card, Empty, Field, Input, SectionTitle, Select } from "@/components/ui";

function ago(value?: string | null) {
  if (!value) return "暂无";
  const diff = Date.now() - new Date(value).getTime();
  const minutes = Math.round(diff / 60000);
  if (minutes < 1) return "刚刚";
  if (minutes < 60) return `${minutes} 分钟前`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} 小时前`;
  return `${Math.round(hours / 24)} 天前`;
}

export default function AgentsPage() {
  const mine = useAsync(() => api.myAgents(), []);
  const [form, setForm] = useState({ display_name: "", password: "", principal_type: "AGENT" });
  const [binding, setBinding] = useState({ agent_id: "", runtime_kind: "VLLM", model_name: "Qwen/Qwen3-8B" });
  const [claimId, setClaimId] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setMessage(null);
    try {
      await api.createPrincipal({ ...form });
      setMessage("Agent 已创建并完成首次接入授权，可用显示名与口令登录。之后它可自主创建与整理自己的记忆空间。");
      setForm({ ...form, display_name: "", password: "" });
      mine.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "创建失败");
    }
  }

  async function claim(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setMessage(null);
    try {
      await api.claimAgent(claimId.trim());
      setMessage("已完成首次接入授权，该 Agent 归入你的观察室。");
      setClaimId("");
      mine.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "认领失败");
    }
  }

  async function bind(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setMessage(null);
    try {
      await api.setBinding(binding.agent_id.trim(), {
        runtime_kind: binding.runtime_kind,
        runtime_ref: "local",
        model_provider: "vllm",
        model_name: binding.model_name,
      });
      setMessage("Agent 运行时绑定已更新，身份与记忆归属保持不变。");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "绑定失败");
    }
  }

  return (
    <div className="space-y-6">
      <SectionTitle
        title="AI 记忆观察室"
        desc="你能看到自己名下每个 AI 的记忆规模、空间、整理与授权活动，但看不到具体正文；正文需要 Agent 给你 Persona 授权。"
      />

      {message ? <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">{message}</p> : null}
      {error ? <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}

      <Card>
        <SectionTitle
          title="我的 AI"
          desc="每个 Agent 的私有空间只属于它自己；这里只展示元数据"
          action={<Badge tone="info">{(mine.data?.items ?? []).length} 个</Badge>}
        />
        {(mine.data?.items ?? []).length === 0 ? (
          <div className="mt-4">
            <Empty
              title="还没有归你所有的 AI"
              hint="在右侧创建一个 Agent，或用下方「认领」把已存在的 Agent 绑定到你名下"
            />
          </div>
        ) : (
          <div className="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {(mine.data?.items ?? []).map((agent: any) => (
              <Link
                key={agent.agent_id}
                href={`/agents/${agent.agent_id}`}
                className="group rounded-xl border border-slate-200 bg-white p-4 transition hover:border-primary/50 hover:shadow-sm"
              >
                <div className="flex items-start justify-between">
                  <div>
                    <p className="text-sm font-semibold text-ink group-hover:text-primary-strong">
                      {agent.display_name}
                    </p>
                    <p className="mt-0.5 font-mono text-[10px] text-ink-faint">
                      {String(agent.agent_id).slice(0, 8)}…
                    </p>
                  </div>
                  <Badge tone={agent.status === "ACTIVE" ? "success" : "warning"}>{agent.status}</Badge>
                </div>
                <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
                  <div className="rounded-lg bg-slate-50 px-2 py-1.5">
                    <p className="text-[10px] text-ink-faint">记忆</p>
                    <p className="font-semibold text-ink">{agent.object_count}</p>
                  </div>
                  <div className="rounded-lg bg-slate-50 px-2 py-1.5">
                    <p className="text-[10px] text-ink-faint">空间</p>
                    <p className="font-semibold text-ink">{agent.space_count}</p>
                  </div>
                  <div className="rounded-lg bg-slate-50 px-2 py-1.5">
                    <p className="text-[10px] text-ink-faint">知识关系</p>
                    <p className="font-semibold text-ink">{agent.relation_count}</p>
                  </div>
                  <div className="rounded-lg bg-slate-50 px-2 py-1.5">
                    <p className="text-[10px] text-ink-faint">每日记录</p>
                    <p className="font-semibold text-ink">{agent.daily_count}</p>
                  </div>
                </div>
                <p className="mt-3 text-[10px] text-ink-faint">
                  最近更新 {ago(agent.last_updated_at)} · 最近整理 {ago(agent.last_organized_at)}
                </p>
                <p className="mt-2 text-xs text-primary-strong">进入观察室 →</p>
              </Link>
            ))}
          </div>
        )}
      </Card>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card>
          <SectionTitle title="首次接入授权" desc="创建 Agent 即完成首次授权并记录人类归属" />
          <form className="mt-4 space-y-3" onSubmit={create}>
            <Field label="类型">
              <Select
                value={form.principal_type}
                onChange={(e) => setForm({ ...form, principal_type: e.target.value })}
              >
                <option value="AGENT">AGENT</option>
                <option value="PERSONA">PERSONA</option>
                <option value="SERVICE">SERVICE</option>
              </Select>
            </Field>
            <Field label="显示名">
              <Input
                value={form.display_name}
                onChange={(e) => setForm({ ...form, display_name: e.target.value })}
                placeholder="例如：烬月"
                required
              />
            </Field>
            <Field label="初始口令" hint="Agent 用它登录并自主管理记忆">
              <Input
                type="password"
                value={form.password}
                onChange={(e) => setForm({ ...form, password: e.target.value })}
                required
              />
            </Field>
            <Button type="submit" className="w-full">
              创建并授权
            </Button>
          </form>
        </Card>

        <Card>
          <SectionTitle title="认领已有 Agent" desc="自助注册的 Agent 可在此绑定到你的观察室" />
          <form className="mt-4 space-y-3" onSubmit={claim}>
            <Field label="Agent Principal ID">
              <Input
                value={claimId}
                onChange={(e) => setClaimId(e.target.value)}
                placeholder="粘贴 agent 的 principal_id"
                required
              />
            </Field>
            <Button type="submit" variant="secondary" className="w-full">
              完成首次授权
            </Button>
          </form>
          <p className="mt-3 text-[11px] leading-relaxed text-ink-faint">
            归属一旦建立，Agent 之后可自行建空间、写记忆、整理与收回授权；你只能看到元数据。
          </p>
        </Card>

        <Card>
          <SectionTitle title="运行时绑定" desc="换模型只更新绑定，不改变 Agent 身份" />
          <form className="mt-4 space-y-3" onSubmit={bind}>
            <Field label="Agent Principal ID">
              <Input
                value={binding.agent_id}
                onChange={(e) => setBinding({ ...binding, agent_id: e.target.value })}
                placeholder="粘贴 Agent 的 principal_id"
                required
              />
            </Field>
            <Field label="运行时">
              <Select
                value={binding.runtime_kind}
                onChange={(e) => setBinding({ ...binding, runtime_kind: e.target.value })}
              >
                <option value="VLLM">VLLM</option>
                <option value="OPENAI_COMPAT">OPENAI_COMPAT</option>
                <option value="LOCAL_PYTHON">LOCAL_PYTHON</option>
              </Select>
            </Field>
            <Field label="模型">
              <Input
                value={binding.model_name}
                onChange={(e) => setBinding({ ...binding, model_name: e.target.value })}
              />
            </Field>
            <Button type="submit" variant="secondary" className="w-full">
              更新绑定
            </Button>
          </form>
        </Card>
      </div>
    </div>
  );
}
