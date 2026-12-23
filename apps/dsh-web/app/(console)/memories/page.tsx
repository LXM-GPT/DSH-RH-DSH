"use client";

import { useState } from "react";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Button, Card, Empty, Field, Input, SectionTitle, Select, Textarea, cn } from "@/components/ui";

const TYPES = ["FACT", "PREFERENCE", "EVENT", "EXPERIENCE", "REFLECTION", "KNOWLEDGE", "DOCUMENT", "NOTE"];

export default function MemoriesPage() {
  const spaces = useAsync(() => api.spaces(), []);
  const [spaceId, setSpaceId] = useState("");
  const [type, setType] = useState("");
  const [tag, setTag] = useState("");
  const [favoriteOnly, setFavoriteOnly] = useState(false);
  const tags = useAsync(() => api.tags(spaceId || undefined), [spaceId]);
  const objects = useAsync(
    () =>
      api.objects({
        space_id: spaceId || undefined,
        object_type: type || undefined,
        tag: tag || undefined,
        pinned: favoriteOnly ? "true" : undefined,
        limit: 50,
      }),
    [spaceId, type, tag, favoriteOnly],
  );

  const [form, setForm] = useState({ space_id: "", object_type: "NOTE", title: "", content: "", tags: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.createObject(
        {
          space_id: form.space_id || spaces.data?.items[0]?.space_id,
          object_type: form.object_type,
          title: form.title,
          content: { text: form.content },
          tags: form.tags
            .split(/[,，\s]+/)
            .map((item) => item.trim())
            .filter(Boolean),
        },
        crypto.randomUUID(),
      );
      setForm({ ...form, title: "", content: "", tags: "" });
      await objects.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "创建失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_380px]">
      <div className="space-y-4">
        <SectionTitle
          title="记忆对象"
          desc="对象内容不可变，修改会生成新版本并保留来源"
          action={
            <div className="flex flex-wrap gap-2">
              <Button
                size="sm"
                variant={favoriteOnly ? "primary" : "secondary"}
                onClick={() => setFavoriteOnly(!favoriteOnly)}
              >
                ★ 仅收藏
              </Button>
              <Select value={spaceId} onChange={(e) => setSpaceId(e.target.value)} className="h-9 w-40">
                <option value="">全部空间</option>
                {spaces.data?.items.map((space) => (
                  <option key={space.space_id} value={space.space_id}>
                    {space.name}
                  </option>
                ))}
              </Select>
              <Select value={type} onChange={(e) => setType(e.target.value)} className="h-9 w-36">
                <option value="">全部类型</option>
                {TYPES.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </Select>
              <Input
                value={tag}
                onChange={(e) => setTag(e.target.value)}
                placeholder="按标签过滤"
                className="h-9 w-32"
              />
            </div>
          }
        />

        <Card className="space-y-2">
          <div className="flex items-center justify-between">
            <p className="text-xs font-medium text-ink-soft">标签总览</p>
            {tag ? (
              <button className="text-[10px] text-primary-strong hover:underline" onClick={() => setTag("")}>
                清除「{tag}」
              </button>
            ) : null}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {(tags.data?.items ?? []).length === 0 ? (
              <p className="text-[11px] text-ink-faint">当前范围暂无标签</p>
            ) : null}
            {(tags.data?.items ?? []).map((item) => (
              <button
                key={item.tag}
                onClick={() => setTag(tag === item.tag ? "" : item.tag)}
                className={cn(
                  "rounded-full px-2.5 py-1 text-[11px] transition",
                  tag === item.tag ? "bg-ink text-white" : "bg-slate-100 text-ink-soft hover:bg-slate-200",
                )}
              >
                #{item.tag}
                <span className="ml-1 opacity-60">{item.object_count}</span>
              </button>
            ))}
          </div>
        </Card>

        {objects.data?.items.length === 0 && !objects.loading ? (
          <Empty title="没有匹配的记忆" hint="调整筛选或在右侧新建" />
        ) : null}

        <div className="space-y-2">
          {objects.data?.items.map((item) => (
            <Link
              key={item.object_id}
              href={`/memories/${item.object_id}`}
              className="block rounded-xl border border-slate-200 bg-white p-4 shadow-card transition hover:border-primary/50"
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-ink">{item.title}</p>
                  <p className="mt-1 line-clamp-2 text-xs text-ink-soft">{item.content_preview || "无内容"}</p>
                </div>
                <div className="flex shrink-0 flex-col items-end gap-1">
                  <button
                    title={item.pinned ? "取消收藏" : "收藏"}
                    onClick={async (event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      await (item.pinned ? api.unpin(item.object_id) : api.pin(item.object_id));
                      await objects.reload();
                    }}
                    className={cn(
                      "text-sm leading-none transition",
                      item.pinned ? "text-amber-500" : "text-slate-300 hover:text-amber-400",
                    )}
                  >
                    ★
                  </button>
                  <Badge tone="info">{item.object_type}</Badge>
                  <span className="text-[10px] text-ink-faint">v{item.current_version_no}</span>
                </div>
              </div>
              <div className="mt-3 flex items-center gap-3 text-[10px] text-ink-faint">
                <span>{item.space_name}</span>
                <span>·</span>
                <span>{new Date(item.updated_at).toLocaleString("zh-CN")}</span>
                {((item.tags as string[]) ?? []).map((value) => (
                  <Badge key={value}>{value}</Badge>
                ))}
              </div>
            </Link>
          ))}
        </div>
      </div>

      <Card className="h-fit">
        <SectionTitle title="新建记忆" desc="写入后自动生成 v1、来源与投影" />
        <form className="mt-4 space-y-3" onSubmit={create}>
          <Field label="空间">
            <Select
              value={form.space_id || spaces.data?.items[0]?.space_id || ""}
              onChange={(e) => setForm({ ...form, space_id: e.target.value })}
            >
              {spaces.data?.items.map((space) => (
                <option key={space.space_id} value={space.space_id}>
                  {space.name}（{space.space_type}）
                </option>
              ))}
            </Select>
          </Field>
          <Field label="类型">
            <Select value={form.object_type} onChange={(e) => setForm({ ...form, object_type: e.target.value })}>
              {TYPES.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="标题">
            <Input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} required />
          </Field>
          <Field label="内容" hint="纯文本会作为检索正文">
            <Textarea
              rows={6}
              value={form.content}
              onChange={(e) => setForm({ ...form, content: e.target.value })}
              required
            />
          </Field>
          <Field label="标签" hint="用逗号或空格分隔，可用于检索过滤">
            <Input value={form.tags} onChange={(e) => setForm({ ...form, tags: e.target.value })} />
          </Field>
          {error ? <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}
          <Button type="submit" className="w-full" disabled={busy || !spaces.data?.items.length}>
            {busy ? "写入中…" : "创建记忆"}
          </Button>
        </form>
      </Card>
    </div>
  );
}
