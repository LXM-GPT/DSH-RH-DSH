"use client";

import Link from "next/link";
import { api } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Card, Empty, SectionTitle } from "@/components/ui";

export default function DashboardPage() {
  const spaces = useAsync(() => api.spaces(), []);
  const objects = useAsync(() => api.objects({ limit: 8 }), []);
  const audit = useAsync(() => api.auditIntegrity().catch(() => null), []);
  const metrics = useAsync(() => api.metrics().catch(() => null), []);

  const spaceCount = spaces.data?.items.length ?? 0;
  const objectCount = objects.data?.items.length ?? 0;
  const activeCount = objects.data?.items.filter((item) => item.status === "ACTIVE").length ?? 0;
  const retrieval = metrics.data?.retrieval;

  return (
    <div className="space-y-6">
      <SectionTitle
        title="记忆总览"
        desc="当前主体可访问的空间、记忆对象与审计链状态"
        action={
          <Link
            href="/memories"
            className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-white hover:bg-primary-strong"
          >
            新建记忆
          </Link>
        }
      />

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="可访问空间" value={spaceCount} hint="RLS 过滤后的可见范围" />
        <Stat label="记忆对象" value={objectCount} hint={`其中活动 ${activeCount} 条`} />
        <Stat
          label="审计链"
          value={audit.data?.intact ? "完整" : audit.data ? "异常" : "—"}
          hint={audit.data ? `${audit.data.events} 条事件` : "需要 audit:read 作用域"}
        />
        <Stat
          label="记忆健康分"
          value={metrics.data ? `${metrics.data.health_score} · ${metrics.data.grade}` : "—"}
          hint={
            metrics.data
              ? `投影覆盖 ${(metrics.data.coverage.projection_ratio * 100).toFixed(0)}% · 溯源覆盖 ${(metrics.data.coverage.provenance_ratio * 100).toFixed(0)}%`
              : "需要 audit:read 作用域"
          }
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <SectionTitle title="最近记忆" desc="按更新时间排序" />
          <div className="mt-4 divide-y divide-slate-100">
            {objects.loading ? <p className="py-6 text-sm text-ink-soft">加载中…</p> : null}
            {objects.data?.items.length === 0 ? (
              <Empty title="还没有记忆对象" hint="先在记忆空间里创建第一条记忆" />
            ) : null}
            {objects.data?.items.map((item) => (
              <Link
                key={item.object_id}
                href={`/memories/${item.object_id}`}
                className="flex items-center justify-between gap-4 py-3 transition hover:bg-slate-50"
              >
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-ink">{item.title}</p>
                  <p className="mt-0.5 truncate text-xs text-ink-faint">
                    {item.content_preview || "（无内容摘要）"}
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <Badge tone="info">{item.object_type}</Badge>
                  <Badge tone={item.status === "ACTIVE" ? "success" : "warning"}>{item.status}</Badge>
                </div>
              </Link>
            ))}
          </div>
        </Card>

        <Card>
          <SectionTitle title="空间" desc="点击进入空间视图" />
          <div className="mt-4 space-y-2">
            {spaces.data?.items.slice(0, 6).map((space) => (
              <Link
                key={space.space_id}
                href={`/spaces?space=${space.space_id}`}
                className="flex items-center justify-between rounded-lg border border-slate-100 px-3 py-2 text-sm hover:border-primary/40"
              >
                <span className="truncate">{space.name}</span>
                <span className="text-xs text-ink-faint">{space.object_count}</span>
              </Link>
            ))}
            {spaces.data?.items.length === 0 ? <Empty title="暂无空间" hint="前往记忆空间创建" /> : null}
          </div>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <SectionTitle title="检索质量" desc="基于最近 500 次检索审计事件" />
          <div className="mt-4 grid grid-cols-2 gap-3 text-sm">
            <Metric label="检索次数" value={retrieval ? retrieval.queries : "—"} />
            <Metric label="平均命中" value={retrieval ? retrieval.avg_hits : "—"} />
            <Metric label="平均耗时" value={retrieval ? `${retrieval.avg_latency_ms} ms` : "—"} />
            <Metric
              label="零结果占比"
              value={retrieval ? `${(retrieval.zero_result_rate * 100).toFixed(0)}%` : "—"}
            />
          </div>
        </Card>

        <Card>
          <SectionTitle title="维护建议" desc="来自记忆库健康评估" />
          <ul className="mt-4 space-y-2 text-sm text-ink-soft">
            {(metrics.data?.suggestions ?? ["需要 audit:read 作用域才能查看评估建议"]).map((tip: string) => (
              <li key={tip} className="rounded-lg bg-slate-50 px-3 py-2">
                {tip}
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="rounded-lg bg-slate-50 px-3 py-2">
      <p className="text-xs text-ink-faint">{label}</p>
      <p className="mt-1 text-sm font-semibold text-ink">{value}</p>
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
