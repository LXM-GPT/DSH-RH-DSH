"use client";

import { useState } from "react";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import { Badge, Button, Card, Empty, Field, Input, SectionTitle, Select } from "@/components/ui";

export default function SearchPage() {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState("HYBRID");
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setResult(await api.search({ query, mode, limit: 10 }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "检索失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <SectionTitle title="记忆检索" desc="向量 + 全文混合召回，结果受 RLS 权限过滤" />

      <Card>
        <form onSubmit={submit} className="flex flex-col gap-3 sm:flex-row">
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="输入要回忆的内容，例如：蓝鲸项目的验收标准"
            className="flex-1"
            required
          />
          <Select value={mode} onChange={(e) => setMode(e.target.value)} className="sm:w-40">
            <option value="HYBRID">混合检索</option>
            <option value="VECTOR">仅向量</option>
            <option value="KEYWORD">仅全文</option>
          </Select>
          <Button type="submit" disabled={busy}>
            {busy ? "检索中…" : "检索"}
          </Button>
        </form>
        {error ? <p className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}
      </Card>

      {result ? (
        <div className="space-y-3">
          <div className="flex items-center justify-between text-xs text-ink-soft">
            <span>
              模式 <Badge tone="info">{result.mode}</Badge> · 命中 {result.items.length} 条
            </span>
            <span>耗时 {result.took_ms} ms</span>
          </div>

          {result.items.length === 0 ? <Empty title="没有命中记忆" hint="尝试更短的关键词或切换检索模式" /> : null}

          {result.items.map((hit: any) => (
            <Link
              key={`${hit.object_id}-${hit.version_no}`}
              href={`/memories/${hit.object_id}`}
              className="block rounded-xl border border-slate-200 bg-white p-4 shadow-card transition hover:border-primary/50"
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-ink">{hit.title}</p>
                  <p className="mt-1 text-xs text-ink-soft">{hit.snippet}</p>
                </div>
                <div className="shrink-0 text-right">
                  <p className="text-sm font-semibold text-primary-strong">{hit.score.toFixed(3)}</p>
                  <p className="text-[10px] text-ink-faint">score</p>
                </div>
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-[10px] text-ink-faint">
                <Badge tone="info">{hit.object_type}</Badge>
                <span>v{hit.version_no}</span>
                {hit.provenance ? <span>来源：{hit.provenance.source_type}</span> : null}
              </div>
            </Link>
          ))}
        </div>
      ) : null}
    </div>
  );
}
