"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Button, Card, Empty, Input, SectionTitle, Select } from "@/components/ui";

type InvokeResult = { tool: string; data: Record<string, any> };
type InvokeLog = { tool: string; items: Record<string, any>[] };

export default function AgentsPage() {
  const providers = useAsync(() => api.providers(), []);
  const agents = useAsync(() => api.agents(), []);
  const tools = useAsync(() => api.tools(), []);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [providerForm, setProviderForm] = useState({
    name: "",
    kind: "MODEL_API",
    adapter: "vllm",
    base_url: "http://localhost:8000/v1",
    api_key: "",
  });
  const [agentForm, setAgentForm] = useState({
    name: "",
    persona: "",
    provider_id: "",
    model_name: "Qwen/Qwen3-8B",
    capability_tags: "coding,review",
  });
  const [toolForm, setToolForm] = useState({
    name: "",
    kind: "LOCAL",
    description: "",
    configValue: "text.stats",
  });
  const [toolAgents, setToolAgents] = useState<Record<string, string>>({});
  const [invokeArgs, setInvokeArgs] = useState('{"text":"DSH-RH 记忆平台"}');
  const [invokeResult, setInvokeResult] = useState<InvokeResult | null>(null);
  const [logs, setLogs] = useState<InvokeLog | null>(null);
  const [usage, setUsage] = useState<{ providerId: string; data: Record<string, any> } | null>(null);

  const loadUsage = async (providerId: string) => {
    setError(null);
    try {
      const data = await api.providerUsage(providerId);
      setUsage({ providerId, data });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "用量加载失败");
    }
  };

  const guard = async (fn: () => Promise<unknown>, ok: string) => {
    setError(null);
    setMessage(null);
    try {
      await fn();
      setMessage(ok);
      await Promise.all([providers.reload(), agents.reload(), tools.reload()]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "操作失败");
    }
  };

  const probeTone = (status?: string) => {
    if (status === "HEALTHY" || status === "CREDENTIAL_OK") return "success" as const;
    if (status === "DEGRADED") return "warning" as const;
    if (status === "UNHEALTHY") return "danger" as const;
    return "neutral" as const;
  };

  return (
    <div className="space-y-6">
      <SectionTitle title="Agent 与工具" desc="Provider 提供模型与运行时，Agent 是稳定身份，工具需要显式授权后才能真实执行" />
      {message ? <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">{message}</p> : null}
      {error ? <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}

      <div className="grid gap-4 xl:grid-cols-3">
        <Card>
          <SectionTitle title="Provider" desc="可在线探活并记录可用性" />
          <div className="mt-3 space-y-2">
            {providers.data?.items.map((provider) => (
              <div key={provider.provider_id} className="rounded-lg border border-slate-100 px-3 py-2 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-ink">{provider.name}</span>
                  <Badge tone={probeTone(provider.last_probe_status ?? undefined)}>
                    {provider.last_probe_status ?? (provider.last_verified_at ? "已验证" : "未探活")}
                  </Badge>
                </div>
                <p className="mt-1 truncate text-ink-faint">
                  {provider.kind} · {provider.adapter}
                  {provider.base_url ? ` · ${provider.base_url}` : ""}
                </p>
                <p className="mt-1 text-[10px] text-ink-faint">
                  默认模型 {provider.default_model ?? "未设置"} · 月度配额{" "}
                  {provider.monthly_token_limit ?? "不限"} tokens
                </p>
                {provider.last_probe_status ? (
                  <p className="mt-1 text-[10px] text-ink-faint">
                    {provider.last_probe_latency_ms !== null ? `${provider.last_probe_latency_ms} ms` : "无耗时"}
                    {provider.last_probe_error ? ` · ${provider.last_probe_error}` : ""}
                  </p>
                ) : null}
                <div className="mt-2 flex items-center gap-3">
                  <button
                    className="text-xs text-primary-strong hover:underline"
                    onClick={() => guard(() => api.probeProvider(provider.provider_id), "Provider 探活已记录")}
                  >
                    探活
                  </button>
                  {!provider.last_verified_at && provider.has_credential ? (
                    <button
                      className="text-xs text-primary-strong hover:underline"
                      onClick={() => guard(() => api.verifyProvider(provider.provider_id), "Provider 凭证已验证")}
                    >
                      验证凭证
                    </button>
                  ) : null}
                  <button
                    className="text-xs text-primary-strong hover:underline"
                    onClick={() => loadUsage(provider.provider_id)}
                  >
                    用量
                  </button>
                </div>
                {usage && usage.providerId === provider.provider_id ? (
                  <div className="mt-2 space-y-1 rounded-md bg-slate-50 px-2 py-2 text-[10px] text-ink-soft">
                    <p>
                      近 {usage.data.days} 天：{usage.data.calls} 次调用 · 成功率{" "}
                      {usage.data.success_rate === null ? "—" : `${Math.round(usage.data.success_rate * 100)}%`} ·{" "}
                      {usage.data.total_tokens} tokens · ${Number(usage.data.total_cost_usd).toFixed(4)}
                    </p>
                    <p>
                      本月 tokens：{usage.data.month_tokens_used} /{" "}
                      {provider.monthly_token_limit ?? "不限"} · 平均延迟 {usage.data.avg_latency_ms} ms
                    </p>
                    {(usage.data.recent ?? [])
                      .filter((item: Record<string, any>) => item.status === "FAILED")
                      .slice(0, 2)
                      .map((item: Record<string, any>) => (
                        <p key={item.invocation_id} className="truncate text-rose-600">
                          失败：{item.error}
                        </p>
                      ))}
                  </div>
                ) : null}
              </div>
            ))}
            {providers.data?.items.length === 0 ? <Empty title="暂无 Provider" /> : null}
          </div>
          <form
            className="mt-4 space-y-2"
            onSubmit={(event) => {
              event.preventDefault();
              guard(async () => {
                await api.createProvider({
                  ...providerForm,
                  api_key: providerForm.api_key || null,
                  capabilities: ["chat"],
                });
                setProviderForm({ ...providerForm, name: "", api_key: "" });
              }, "Provider 已创建");
            }}
          >
            <Input
              placeholder="名称，例如 本地 vLLM"
              value={providerForm.name}
              onChange={(e) => setProviderForm({ ...providerForm, name: e.target.value })}
              className="h-9"
              required
            />
            <Select
              value={providerForm.kind}
              onChange={(e) => setProviderForm({ ...providerForm, kind: e.target.value })}
              className="h-9"
            >
              {["MODEL_API", "WEB_AI", "AGENT_RUNTIME", "DESKTOP_APP", "EXTERNAL_AGENT"].map((kind) => (
                <option key={kind} value={kind}>
                  {kind}
                </option>
              ))}
            </Select>
            <Input
              placeholder="适配器，例如 vllm / openai"
              value={providerForm.adapter}
              onChange={(e) => setProviderForm({ ...providerForm, adapter: e.target.value })}
              className="h-9"
              required
            />
            <Input
              placeholder="Base URL"
              value={providerForm.base_url}
              onChange={(e) => setProviderForm({ ...providerForm, base_url: e.target.value })}
              className="h-9"
            />
            <Input
              placeholder="API Key（加密存储）"
              value={providerForm.api_key}
              onChange={(e) => setProviderForm({ ...providerForm, api_key: e.target.value })}
              className="h-9"
            />
            <Button type="submit" size="sm" className="w-full">
              新增 Provider
            </Button>
          </form>
        </Card>

        <Card>
          <SectionTitle title="Agent" />
          <div className="mt-3 space-y-2">
            {agents.data?.items.map((agent) => (
              <div key={agent.agent_id} className="rounded-lg border border-slate-100 px-3 py-2 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-ink">{agent.name}</span>
                  <Badge tone={agent.status === "ACTIVE" ? "success" : "warning"}>{agent.status}</Badge>
                </div>
                <p className="mt-1 text-ink-faint">{agent.persona || "无 Persona"}</p>
                <p className="mt-1 text-[10px] text-ink-faint">
                  {agent.capability_tags?.join(", ") || "无标签"} · {agent.model_name || "未绑定模型"}
                </p>
                <p className="mt-1 text-[10px] text-ink-faint">
                  成功 {agent.success_count} · 失败 {agent.failure_count}
                </p>
              </div>
            ))}
            {agents.data?.items.length === 0 ? <Empty title="暂无 Agent" /> : null}
          </div>
          <form
            className="mt-4 space-y-2"
            onSubmit={(event) => {
              event.preventDefault();
              guard(async () => {
                await api.createAgent({
                  name: agentForm.name,
                  persona: agentForm.persona,
                  provider_id: agentForm.provider_id || null,
                  model_name: agentForm.model_name,
                  capability_tags: agentForm.capability_tags.split(",").map((tag) => tag.trim()).filter(Boolean),
                });
                setAgentForm({ ...agentForm, name: "", persona: "" });
              }, "Agent 已创建");
            }}
          >
            <Input
              placeholder="Agent 名称"
              value={agentForm.name}
              onChange={(e) => setAgentForm({ ...agentForm, name: e.target.value })}
              className="h-9"
              required
            />
            <Input
              placeholder="Persona 描述"
              value={agentForm.persona}
              onChange={(e) => setAgentForm({ ...agentForm, persona: e.target.value })}
              className="h-9"
            />
            <Select
              value={agentForm.provider_id}
              onChange={(e) => setAgentForm({ ...agentForm, provider_id: e.target.value })}
              className="h-9"
            >
              <option value="">不绑定 Provider</option>
              {providers.data?.items.map((provider) => (
                <option key={provider.provider_id} value={provider.provider_id}>
                  {provider.name}
                </option>
              ))}
            </Select>
            <Input
              placeholder="能力标签，逗号分隔"
              value={agentForm.capability_tags}
              onChange={(e) => setAgentForm({ ...agentForm, capability_tags: e.target.value })}
              className="h-9"
            />
            <Button type="submit" size="sm" className="w-full">
              新增 Agent
            </Button>
          </form>
        </Card>

        <Card>
          <SectionTitle title="工具注册表" desc="LOCAL / HTTP / MCP 均真实执行" />
          <div className="mt-3 space-y-2">
            {tools.data?.items.map((tool) => (
              <div key={tool.tool_id} className="rounded-lg border border-slate-100 px-3 py-2 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-ink">{tool.name}</span>
                  <Badge tone="info">{tool.kind}</Badge>
                </div>
                <p className="mt-1 text-ink-faint">{tool.description || "无描述"}</p>
                <p className="mt-1 truncate font-mono text-[10px] text-ink-faint">
                  {tool.config?.handler || tool.config?.url || "未配置执行入口"}
                </p>
                <div className="mt-2 flex items-center gap-2">
                  <Select
                    className="h-8 flex-1 text-xs"
                    value={toolAgents[tool.tool_id] ?? ""}
                    onChange={(event) =>
                      setToolAgents({ ...toolAgents, [tool.tool_id]: event.target.value })
                    }
                  >
                    <option value="">选择 Agent…</option>
                    {agents.data?.items.map((agent) => (
                      <option key={agent.agent_id} value={agent.agent_id}>
                        {agent.name}
                      </option>
                    ))}
                  </Select>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      const agentId = toolAgents[tool.tool_id];
                      if (!agentId) {
                        setError("请先选择执行该工具的 Agent");
                        return;
                      }
                      guard(async () => {
                        let args: Record<string, unknown> = {};
                        try {
                          args = invokeArgs.trim() ? JSON.parse(invokeArgs) : {};
                        } catch {
                          throw new ApiError(422, "BAD_JSON", "调用参数必须是合法 JSON");
                        }
                        if (!tool.config?.handler && !tool.config?.url) {
                          throw new ApiError(422, "NO_ENDPOINT", "该工具未配置执行入口，请重新注册并填写配置");
                        }
                        const data = await api.invokeTool(tool.tool_id, { agent_id: agentId, arguments: args });
                        setInvokeResult({ tool: tool.name, data });
                      }, "工具调用已记录");
                    }}
                  >
                    调用
                  </Button>
                </div>
                <div className="mt-1 flex items-center gap-3">
                  <button
                    className="text-[10px] text-primary-strong hover:underline"
                    onClick={() =>
                      guard(async () => {
                        const agentId = toolAgents[tool.tool_id];
                        if (!agentId) throw new ApiError(422, "NO_AGENT", "请先选择 Agent");
                        await api.grantTool(tool.tool_id, { agent_id: agentId, permissions: ["INVOKE"] });
                      }, "工具已授权给 Agent")
                    }
                  >
                    授权
                  </button>
                  <button
                    className="text-[10px] text-rose-600 hover:underline"
                    onClick={() =>
                      guard(async () => {
                        const agentId = toolAgents[tool.tool_id];
                        if (!agentId) throw new ApiError(422, "NO_AGENT", "请先选择 Agent");
                        await api.revokeTool(tool.tool_id, agentId);
                      }, "已撤销该 Agent 的工具授权")
                    }
                  >
                    撤销授权
                  </button>
                  <button
                    className="text-[10px] text-ink-soft hover:underline"
                    onClick={() =>
                      guard(async () => {
                        const data = await api.toolInvocations(tool.tool_id);
                        setLogs({ tool: tool.name, items: data.items.slice(0, 6) });
                      }, "已加载调用日志")
                    }
                  >
                    调用日志
                  </button>
                </div>
              </div>
            ))}
            {tools.data?.items.length === 0 ? <Empty title="暂无工具" /> : null}
          </div>
          <form
            className="mt-4 space-y-2"
            onSubmit={(event) => {
              event.preventDefault();
              guard(async () => {
                const config =
                  toolForm.kind === "LOCAL"
                    ? { handler: toolForm.configValue || "text.stats" }
                    : toolForm.configValue
                      ? { url: toolForm.configValue, timeout: 5 }
                      : {};
                await api.createTool({
                  name: toolForm.name,
                  kind: toolForm.kind,
                  description: toolForm.description,
                  input_schema: {},
                  config,
                });
                setToolForm({ name: "", kind: "LOCAL", description: "", configValue: "text.stats" });
              }, "工具已注册");
            }}
          >
            <Input
              placeholder="工具名称"
              value={toolForm.name}
              onChange={(e) => setToolForm({ ...toolForm, name: e.target.value })}
              className="h-9"
              required
            />
            <Select
              value={toolForm.kind}
              onChange={(e) =>
                setToolForm({
                  ...toolForm,
                  kind: e.target.value,
                  configValue: e.target.value === "LOCAL" ? "text.stats" : "",
                })
              }
              className="h-9"
            >
              <option value="LOCAL">LOCAL（内置处理器）</option>
              <option value="MCP">MCP（JSON-RPC）</option>
              <option value="HTTP">HTTP（REST）</option>
            </Select>
            <Input
              placeholder={toolForm.kind === "LOCAL" ? "处理器：text.stats / echo / hash.sha256" : "执行地址，例如 http://localhost:9000/tool"}
              value={toolForm.configValue}
              onChange={(e) => setToolForm({ ...toolForm, configValue: e.target.value })}
              className="h-9"
            />
            <Input
              placeholder="描述"
              value={toolForm.description}
              onChange={(e) => setToolForm({ ...toolForm, description: e.target.value })}
              className="h-9"
            />
            <Button type="submit" size="sm" className="w-full">
              注册工具
            </Button>
          </form>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <SectionTitle title="调用参数" desc="调用前可用 JSON 传入 arguments" />
          <Input
            className="mt-3 font-mono text-xs"
            value={invokeArgs}
            onChange={(e) => setInvokeArgs(e.target.value)}
            placeholder='{"text":"hello"}'
          />
          {invokeResult ? (
            <div className="mt-3 rounded-lg border border-slate-100 p-3 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-medium text-ink">{invokeResult.tool}</span>
                <Badge tone={invokeResult.data.status === "SUCCEEDED" ? "success" : "danger"}>
                  {invokeResult.data.status}
                </Badge>
              </div>
              <p className="mt-1 text-ink-faint">
                耗时 {invokeResult.data.latency_ms} ms · 安全判定 {invokeResult.data.safety_verdict}
                {invokeResult.data.error_code ? ` · ${invokeResult.data.error_code}` : ""}
              </p>
              {invokeResult.data.error_message ? (
                <p className="mt-1 text-rose-600">{invokeResult.data.error_message}</p>
              ) : null}
              <pre className="mt-2 max-h-56 overflow-auto rounded-lg bg-slate-50 p-2 font-mono text-[10px] text-ink-soft">
                {JSON.stringify(invokeResult.data.output ?? {}, null, 2)}
              </pre>
            </div>
          ) : (
            <p className="mt-3 text-xs text-ink-faint">选择工具与 Agent 后点击“调用”，结果会显示在这里。</p>
          )}
        </Card>

        <Card>
          <SectionTitle title="调用日志" desc="含成功、失败与拒绝记录" />
          {logs ? (
            <div className="mt-3 space-y-2">
              {logs.items.length === 0 ? <p className="text-xs text-ink-faint">暂无调用记录</p> : null}
              {logs.items.map((item) => (
                <div key={item.invocation_id} className="rounded-lg border border-slate-100 px-3 py-2 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-ink">{logs.tool}</span>
                    <Badge
                      tone={
                        item.status === "SUCCEEDED" ? "success" : item.status === "FAILED" ? "danger" : "warning"
                      }
                    >
                      {item.status}
                    </Badge>
                  </div>
                  <p className="mt-1 text-ink-faint">
                    {item.agent_name || "未知 Agent"} · {item.latency_ms ?? 0} ms
                    {item.error_code ? ` · ${item.error_code}` : ""}
                    {item.error_message ? ` · ${item.error_message}` : ""}
                  </p>
                </div>
              ))}
            </div>
          ) : (
            <p className="mt-3 text-xs text-ink-faint">点击工具卡片里的“调用日志”查看最近记录。</p>
          )}
        </Card>
      </div>
    </div>
  );
}
