"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Button, Card, Empty, SectionTitle } from "@/components/ui";

export default function AuditPage() {
  const integrity = useAsync(() => api.auditIntegrity(), []);
  const events = useAsync(() => api.auditEvents({ limit: "50" }), []);
  const maintenance = useAsync(() => api.maintenance(), []);
  const lifecycle = useAsync(() => api.lifecycle(), []);
  const [notice, setNotice] = useState<string | null>(null);

  return (
    <div className="space-y-6">
      <SectionTitle
        title="审计与维护"
        desc="审计事件追加写并串成哈希链；维护报告给出记忆库健康度"
        action={
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              integrity.reload();
              events.reload();
              maintenance.reload();
            }}
          >
            刷新
          </Button>
        }
      />

      <div className="grid gap-4 lg:grid-cols-3">
        <Card>
          <SectionTitle title="审计链" />
          {integrity.data ? (
            <div className="mt-3 space-y-2 text-sm">
              <div className="flex items-center justify-between">
                <span className="text-ink-soft">完整性</span>
                <Badge tone={integrity.data.intact ? "success" : "danger"}>
                  {integrity.data.intact ? "完整" : "异常"}
                </Badge>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-ink-soft">事件数</span>
                <span className="font-medium text-ink">{integrity.data.events}</span>
              </div>
              <p className="break-all font-mono text-[10px] text-ink-faint">head {integrity.data.head}</p>
            </div>
          ) : (
            <p className="mt-3 text-xs text-ink-soft">需要 audit:read 作用域</p>
          )}
        </Card>

        <Card>
          <SectionTitle title="记忆库统计" />
          {maintenance.data ? (
            <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
              {Object.entries(maintenance.data.counts).map(([key, value]) => (
                <div key={key} className="rounded-lg bg-slate-50 px-3 py-2">
                  <p className="text-ink-faint">{key}</p>
                  <p className="mt-1 text-sm font-semibold text-ink">{String(value)}</p>
                </div>
              ))}
            </div>
          ) : null}
        </Card>

        <Card>
          <SectionTitle title="生命周期" desc="到期记忆自动归档，可随时恢复" />
          <div className="mt-3 space-y-2 text-sm">
            <div className="flex items-center justify-between">
              <span className="text-ink-soft">活跃 / 已归档</span>
              <span className="font-medium text-ink">
                {lifecycle.data ? `${lifecycle.data.active} / ${lifecycle.data.archived}` : "—"}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-ink-soft">7 天内到期</span>
              <span className="font-medium text-ink">{lifecycle.data ? lifecycle.data.expiring_in_7_days : "—"}</span>
            </div>
            <Button
              size="sm"
              variant="secondary"
              onClick={async () => {
                const result = await api.runLifecycle();
                setNotice(`已归档 ${result.expired} 条到期记忆`);
                await Promise.all([lifecycle.reload(), maintenance.reload(), integrity.reload()]);
              }}
            >
              运行到期归档
            </Button>
            {notice ? <p className="text-xs text-emerald-700">{notice}</p> : null}
          </div>
        </Card>

        <Card>
          <SectionTitle title="健康缺口" />
          {maintenance.data ? (
            <div className="mt-3 space-y-2 text-xs">
              {Object.entries(maintenance.data.gaps).map(([key, value]) => (
                <div key={key} className="flex items-center justify-between">
                  <span className="text-ink-soft">{key}</span>
                  <span className={Number(value) > 0 ? "text-amber-600" : "text-emerald-600"}>{String(value)}</span>
                </div>
              ))}
              <ul className="mt-2 space-y-1 text-ink-soft">
                {maintenance.data.recommendations.map((tip: string) => (
                  <li key={tip}>· {tip}</li>
                ))}
              </ul>
            </div>
          ) : null}
        </Card>
      </div>

      <Card>
        <SectionTitle title="审计事件" desc="按时间倒序，含主体、对象与哈希" />
        <div className="mt-4 space-y-2">
          {events.data?.items.length === 0 ? <Empty title="暂无事件" /> : null}
          {events.data?.items.map((event) => (
            <div key={event.event_id} className="rounded-lg border border-slate-100 px-3 py-2 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Badge tone="info">{event.event_type}</Badge>
                  <span className="text-ink-soft">
                    {event.subject_kind}
                    {event.subject_id ? ` · ${String(event.subject_id).slice(0, 8)}…` : ""}
                  </span>
                </div>
                <span className="text-ink-faint">{new Date(event.occurred_at).toLocaleString("zh-CN")}</span>
              </div>
              <p className="mt-1 break-all font-mono text-[10px] text-ink-faint">
                {String(event.entry_hash).slice(0, 32)}…
              </p>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}
