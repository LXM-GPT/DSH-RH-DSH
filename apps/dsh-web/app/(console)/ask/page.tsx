"use client";

import { useState } from "react";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Button, Card, Empty, Field, Input, SectionTitle, Select } from "@/components/ui";

const TYPES = ["FACT", "PREFERENCE", "EVENT", "EXPERIENCE", "REFLECTION", "KNOWLEDGE", "DOCUMENT", "NOTE"];

export default function AskPage() {
  const spaces = useAsync(() => api.spaces(), []);
  const health = useAsync(() => api.embeddingStatus(true), []);
  const [question, setQuestion] = useState("");
  const [spaceId, setSpaceId] = useState("");
  const [type, setType] = useState("");
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setSaved(null);
    try {
      setResult(
        await api.ask({
          question,
          space_id: spaceId || undefined,
          object_type: type || undefined,
          limit: 5,
        }),
      );
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message}（${err.code}）` : "问答失败");
    } finally {
      setBusy(false);
    }
  }

  async function saveAnswer() {
    if (!result?.answer) return;
    setSaved(null);
    setError(null);
    try {
      const created = await api.createObject(
        {
          space_id: spaceId || spaces.data?.items[0]?.space_id,
          object_type: "KNOWLEDGE",
          title: question.slice(0, 60),
          content: {
            text: `${result.answer}\n\n依据：${(result.citations ?? [])
              .map((item: any) => item.title)
              .join("、")}`,
          },
          tags: ["ai-answer"],
        },
        crypto.randomUUID(),
      );
      setSaved(created.object_id);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message}（${err.code}）` : "保存失败");
    }
  }

  return (
    <div className="space-y-5">
      <SectionTitle
        title="记忆问答"
        desc="先检索你的记忆，再由 vLLM 基于召回片段作答；模型不可用时只返回证据"
      />

      <Card className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`h-2 w-2 rounded-full ${
              health.data?.ok ? "bg-emerald-500" : health.loading ? "bg-slate-300" : "bg-rose-500"
            }`}
          />
          <span className="text-ink-soft">向量服务</span>
          <span className="font-medium text-ink">{health.data?.model ?? "BAAI/bge-m3"}</span>
          <span className="text-ink-faint">
            {health.data?.dimension ?? 1024} 维
            {health.data?.latency_ms != null ? ` · ${health.data.latency_ms} ms` : ""}
          </span>
        </div>
        <span className="text-ink-faint">
          {health.loading
            ? "检测中…"
            : health.data?.ok
              ? "已连通，可做语义检索与问答"
              : `不可用：${health.data?.error ?? "未知原因"}（问答会自动降级为关键词检索）`}
        </span>
      </Card>

      <Card>
        <form onSubmit={submit} className="space-y-3">
          <Input
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="例如：蓝鲸项目的验收标准是什么？"
            required
          />
          <div className="flex flex-wrap items-end gap-2">
            <Select value={spaceId} onChange={(event) => setSpaceId(event.target.value)} className="h-9 w-44">
              <option value="">全部空间</option>
              {spaces.data?.items.map((space) => (
                <option key={space.space_id} value={space.space_id}>
                  {space.name}
                </option>
              ))}
            </Select>
            <Select value={type} onChange={(event) => setType(event.target.value)} className="h-9 w-40">
              <option value="">全部类型</option>
              {TYPES.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </Select>
            <Button type="submit" disabled={busy}>
              {busy ? "思考中…" : "提问"}
            </Button>
          </div>
        </form>
        {error ? <p className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}
      </Card>

      {result ? (
        <div className="space-y-4">
          <Card>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <SectionTitle
                title={result.status === "ANSWERED" ? "回答" : result.status === "NO_CONTEXT" ? "没有可用记忆" : "模型不可用，仅返回证据"}
                desc={`模型 ${result.model} · 召回 ${result.citations.length} 条 · ${result.took_ms} ms`}
              />
              {result.status === "ANSWERED" ? (
                <div className="flex items-center gap-2">
                  {saved ? (
                    <Link href={`/memories/${saved}`} className="text-xs text-primary-strong hover:underline">
                      已保存，查看记忆 →
                    </Link>
                  ) : null}
                  <Button size="sm" variant="secondary" onClick={saveAnswer}>
                    保存为记忆
                  </Button>
                </div>
              ) : null}
            </div>
            {result.answer ? (
              <p className="mt-3 whitespace-pre-wrap rounded-lg bg-slate-50 p-4 text-sm leading-relaxed text-ink">
                {result.answer}
              </p>
            ) : (
              <p className="mt-3 rounded-lg bg-amber-50 p-3 text-xs text-amber-700">
                {result.status === "NO_CONTEXT"
                  ? "当前范围内没有检索到相关记忆，换个问法或先补充记忆。"
                  : `生成不可用：${result.degraded_reason ?? "未知原因"}。下面的证据仍可用于人工判断。`}
              </p>
            )}
          </Card>

          <Card>
            <SectionTitle title="证据来源" desc="回答只能基于这些片段" />
            <div className="mt-3 space-y-2">
              {(result.citations ?? []).length === 0 ? (
                <Empty title="没有召回证据" />
              ) : (
                (result.citations as any[]).map((item, index) => (
                  <Link
                    key={item.object_id}
                    href={`/memories/${item.object_id}`}
                    className="block rounded-lg border border-slate-100 px-3 py-2 transition hover:border-primary/50"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm text-ink">
                        <span className="mr-2 text-[10px] text-ink-faint">[{index + 1}]</span>
                        {item.title}
                      </span>
                      <Badge tone="info">{item.object_type}</Badge>
                    </div>
                    <p className="mt-1 line-clamp-2 text-xs text-ink-soft">{item.snippet}</p>
                    <p className="mt-1 text-[10px] text-ink-faint">相关度 {item.score.toFixed(3)}</p>
                  </Link>
                ))
              )}
            </div>
          </Card>
        </div>
      ) : null}
    </div>
  );
}
