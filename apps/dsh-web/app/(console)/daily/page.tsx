"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Button, Card, Empty, Field, SectionTitle, Select, Textarea, cn } from "@/components/ui";

const WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"];

function pad(value: number) {
  return String(value).padStart(2, "0");
}

function isoDay(date: Date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function monthBounds(month: Date) {
  const first = new Date(month.getFullYear(), month.getMonth(), 1);
  const last = new Date(month.getFullYear(), month.getMonth() + 1, 0);
  return { start: isoDay(first), end: isoDay(last), first, last };
}

function monthGrid(month: Date) {
  const { first } = monthBounds(month);
  const offset = (first.getDay() + 6) % 7;
  const cells: Array<Date | null> = Array.from({ length: offset }, () => null);
  const total = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
  for (let day = 1; day <= total; day += 1) {
    cells.push(new Date(month.getFullYear(), month.getMonth(), day));
  }
  while (cells.length % 7 !== 0) cells.push(null);
  return cells;
}

export default function DailyPage() {
  const today = isoDay(new Date());
  const [month, setMonth] = useState(() => {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), 1);
  });
  const [selected, setSelected] = useState(today);
  const [draft, setDraft] = useState("");
  const [spaceId, setSpaceId] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const bounds = useMemo(() => monthBounds(month), [month]);
  const cells = useMemo(() => monthGrid(month), [month]);

  const timeline = useAsync(
    () => api.timeline(bounds.start, bounds.end, { limit: 1000 }),
    [bounds.start, bounds.end],
  );
  const spaces = useAsync(() => api.spaces(), []);
  const note = useAsync(() => api.dailyNote(selected), [selected]);

  const days = useMemo(() => {
    const index: Record<string, { created: number; updated: number }> = {};
    for (const item of timeline.data?.days ?? []) {
      index[item.date] = { created: item.created, updated: item.updated };
    }
    return index;
  }, [timeline.data]);

  useEffect(() => {
    const content = note.data?.object?.content;
    const text = typeof content === "string" ? content : content?.text ?? "";
    setDraft(text);
    setMessage(null);
    setError(null);
  }, [note.data]);

  const dayItems = useMemo(() => {
    const items = timeline.data?.items ?? [];
    return items.filter((item: any) => item.created_day === selected || item.updated_day === selected);
  }, [timeline.data, selected]);

  async function save() {
    setSaving(true);
    setMessage(null);
    setError(null);
    try {
      const existingId = note.data?.object?.object_id as string | undefined;
      const objectId =
        existingId ?? (await api.ensureDailyNote(selected, spaceId || undefined)).object.object_id;
      await api.updateObject(objectId, { content: { text: draft }, change_summary: "更新每日笔记" });
      await Promise.all([note.reload(), timeline.reload()]);
      setMessage("每日笔记已保存");
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message}（${err.code}）` : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  function shiftMonth(delta: number) {
    const next = new Date(month.getFullYear(), month.getMonth() + delta, 1);
    setMonth(next);
    setSelected(isoDay(next));
  }

  const active = dayItems.length;
  const noteObject = note.data?.object;

  return (
    <div className="space-y-5">
      <SectionTitle
        title="每日笔记"
        desc="像 Obsidian 的 Daily Notes：按自然日写日记，并看到当天创建与更新的记忆"
        action={
          <div className="flex items-center gap-2">
            <Button variant="secondary" size="sm" onClick={() => shiftMonth(-1)}>
              上个月
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                const now = new Date();
                setMonth(new Date(now.getFullYear(), now.getMonth(), 1));
                setSelected(today);
              }}
            >
              回到今天
            </Button>
            <Button variant="secondary" size="sm" onClick={() => shiftMonth(1)}>
              下个月
            </Button>
          </div>
        }
      />

      {message ? <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">{message}</p> : null}
      {error ? <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}

      <div className="grid gap-5 xl:grid-cols-[minmax(0,420px)_1fr]">
        <Card className="space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-ink">
              {month.getFullYear()} 年 {month.getMonth() + 1} 月
            </h3>
            <span className="text-xs text-ink-faint">
              本月活跃 {Object.values(days).reduce((sum, item) => sum + item.updated, 0)} 条
            </span>
          </div>
          <div className="grid grid-cols-7 gap-1 text-center text-[10px] text-ink-faint">
            {WEEKDAYS.map((label) => (
              <span key={label}>{label}</span>
            ))}
          </div>
          <div className="grid grid-cols-7 gap-1">
            {cells.map((cell, index) => {
              if (!cell) return <span key={`blank-${index}`} />;
              const key = isoDay(cell);
              const stats = days[key];
              const count = stats ? stats.created + stats.updated : 0;
              const isSelected = key === selected;
              const isToday = key === today;
              return (
                <button
                  key={key}
                  onClick={() => setSelected(key)}
                  className={cn(
                    "flex h-14 flex-col items-start justify-between rounded-lg border px-1.5 py-1 text-left text-xs transition",
                    isSelected
                      ? "border-primary bg-primary-soft text-primary-strong"
                      : "border-slate-100 hover:border-primary/40 hover:bg-slate-50",
                    isToday && !isSelected ? "border-primary/50" : "",
                  )}
                >
                  <span className={cn("font-medium", isSelected ? "" : "text-ink-soft")}>{cell.getDate()}</span>
                  {count > 0 ? (
                    <span className="rounded-full bg-white px-1.5 text-[10px] font-medium text-primary-strong shadow-sm">
                      {count}
                    </span>
                  ) : (
                    <span className="text-[10px] text-transparent">0</span>
                  )}
                </button>
              );
            })}
          </div>
          <p className="text-[11px] text-ink-faint">
            数字为该日创建 + 更新的记忆条数；点击日期切换右侧日记。
          </p>
        </Card>

        <div className="space-y-4">
          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-ink">{selected} 每日笔记</h3>
                <p className="mt-0.5 text-xs text-ink-faint">
                  {noteObject ? `对象 ${noteObject.object_id.slice(0, 8)} · 版本 ${noteObject.current_version_no}` : "尚未创建"}
                </p>
              </div>
              <div className="flex items-center gap-2">
                {noteObject ? (
                  <Link
                    href={`/memories/${noteObject.object_id}`}
                    className="text-xs text-ink-soft hover:text-primary-strong"
                  >
                    打开详情 →
                  </Link>
                ) : null}
                <Button size="sm" onClick={save} disabled={saving}>
                  {saving ? "保存中…" : "保存"}
                </Button>
              </div>
            </div>
            {!noteObject ? (
              <Field label="创建到空间" hint="首次保存会创建一条带 daily 标签的 NOTE 对象">
                <Select value={spaceId} onChange={(event) => setSpaceId(event.target.value)}>
                  <option value="">默认（优先私人空间）</option>
                  {(spaces.data?.items ?? []).map((space: any) => (
                    <option key={space.space_id} value={space.space_id}>
                      {space.name}
                    </option>
                  ))}
                </Select>
              </Field>
            ) : null}
            <Textarea
              rows={10}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder="今天做了什么、学到什么、明天要做什么……"
            />
          </Card>

          <Card className="space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-ink">当日记忆</h3>
              <Badge tone={active ? "info" : "neutral"}>{active} 条</Badge>
            </div>
            {dayItems.length === 0 ? (
              <Empty title="这一天还没有记忆" hint="创建或更新记忆后会自动出现在时间流里" />
            ) : (
              <ul className="divide-y divide-slate-100">
                {dayItems.map((item: any) => (
                  <li key={item.object_id} className="py-2">
                    <Link href={`/memories/${item.object_id}`} className="group flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-ink group-hover:text-primary-strong">
                          {item.title}
                        </p>
                        <p className="mt-0.5 truncate text-xs text-ink-faint">
                          {item.space_name} · {item.object_type}
                          {item.content_preview ? ` · ${item.content_preview.slice(0, 60)}` : ""}
                        </p>
                      </div>
                      <span className="shrink-0 text-[10px] text-ink-faint">
                        {item.created_day === selected ? "创建" : ""}
                        {item.created_day === selected && item.updated_day === selected ? " / " : ""}
                        {item.updated_day === selected ? "更新" : ""}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
