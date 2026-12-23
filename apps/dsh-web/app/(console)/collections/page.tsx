"use client";

import { useState } from "react";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Button, Card, Empty, Field, Input, SectionTitle, Select, Textarea, cn } from "@/components/ui";

const COLORS = ["#10b981", "#0284c7", "#a855f7", "#f97316", "#e11d48", "#64748b"];

export default function CollectionsPage() {
  const collections = useAsync(() => api.collections(), []);
  const objects = useAsync(() => api.objects({ limit: 100 }), []);
  const [selectedId, setSelectedId] = useState("");
  const items = useAsync(
    () => (selectedId ? api.collectionItems(selectedId) : Promise.resolve({ items: [] })),
    [selectedId],
  );

  const [form, setForm] = useState({ name: "", description: "", color: COLORS[0] });
  const [objectToAdd, setObjectToAdd] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const selected = collections.data?.items.find((item) => item.collection_id === selectedId) ?? null;

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setMessage(null);
    setError(null);
    try {
      await fn();
      setMessage(ok);
      await Promise.all([collections.reload(), items.reload()]);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message}（${err.code}）` : "操作失败");
    }
  };

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setMessage(null);
    setError(null);
    try {
      const created = await api.createCollection({
        name: form.name,
        description: form.description || undefined,
        color: form.color,
      });
      setForm({ name: "", description: "", color: COLORS[0] });
      setSelectedId(created.collection_id);
      setMessage("集合已创建");
      await collections.reload();
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message}（${err.code}）` : "创建失败");
    }
  }

  return (
    <div className="space-y-5">
      <SectionTitle
        title="集合"
        desc="把同主题的多条记忆编成一组；收藏是单条标记，集合是可复用的组织单元"
        action={
          <Link href="/graph" className="text-xs text-ink-soft hover:text-primary-strong">
            去图谱看看 →
          </Link>
        }
      />

      {message ? <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">{message}</p> : null}
      {error ? <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}

      <div className="grid gap-5 xl:grid-cols-[340px_1fr]">
        <div className="space-y-4">
          <Card className="space-y-3">
            <SectionTitle title="新建集合" />
            <form className="space-y-3" onSubmit={create}>
              <Field label="名称">
                <Input
                  value={form.name}
                  onChange={(event) => setForm({ ...form, name: event.target.value })}
                  placeholder="例如：蓝鲸项目验收"
                  required
                />
              </Field>
              <Field label="说明">
                <Textarea
                  rows={2}
                  value={form.description}
                  onChange={(event) => setForm({ ...form, description: event.target.value })}
                  placeholder="这个集合解决什么问题，可选"
                />
              </Field>
              <Field label="颜色">
                <div className="flex gap-2">
                  {COLORS.map((color) => (
                    <button
                      key={color}
                      type="button"
                      onClick={() => setForm({ ...form, color })}
                      className={cn(
                        "h-6 w-6 rounded-full border-2 transition",
                        form.color === color ? "border-ink" : "border-transparent",
                      )}
                      style={{ backgroundColor: color }}
                      aria-label={color}
                    />
                  ))}
                </div>
              </Field>
              <Button type="submit" className="w-full">
                创建集合
              </Button>
            </form>
          </Card>

          <Card className="space-y-2">
            <SectionTitle title="我的集合" desc={`共 ${collections.data?.items.length ?? 0} 个`} />
            {collections.data?.items.length === 0 ? (
              <p className="text-xs text-ink-faint">还没有集合，先在上方创建一个</p>
            ) : null}
            {(collections.data?.items ?? []).map((collection) => (
              <div
                key={collection.collection_id}
                className={cn(
                  "flex items-center justify-between rounded-lg border px-3 py-2 transition",
                  selectedId === collection.collection_id
                    ? "border-primary/50 bg-primary-soft"
                    : "border-slate-100 hover:border-primary/30",
                )}
              >
                <button
                  onClick={() => setSelectedId(collection.collection_id)}
                  className="flex min-w-0 flex-1 items-center gap-2 text-left"
                >
                  <span
                    className="h-2.5 w-2.5 shrink-0 rounded-full"
                    style={{ backgroundColor: collection.color ?? "#10b981" }}
                  />
                  <span className="min-w-0">
                    <span className="block truncate text-sm text-ink">{collection.name}</span>
                    <span className="block text-[10px] text-ink-faint">
                      {collection.item_count} 条记忆
                      {collection.description ? ` · ${collection.description}` : ""}
                    </span>
                  </span>
                </button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    if (selectedId === collection.collection_id) setSelectedId("");
                    run(() => api.deleteCollection(collection.collection_id), "集合已删除");
                  }}
                >
                  删除
                </Button>
              </div>
            ))}
          </Card>
        </div>

        <Card className="min-h-[420px]">
          {!selected ? (
            <Empty title="选择一个集合" hint="左侧点击集合查看其中的记忆，或新建一个集合" />
          ) : (
            <div className="space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h3 className="flex items-center gap-2 text-base font-semibold text-ink">
                    <span
                      className="h-2.5 w-2.5 rounded-full"
                      style={{ backgroundColor: selected.color ?? "#10b981" }}
                    />
                    {selected.name}
                  </h3>
                  <p className="mt-1 text-xs text-ink-soft">
                    {selected.description || "无说明"} · {items.data?.items.length ?? 0} 条记忆
                  </p>
                </div>
                <div className="flex items-end gap-2">
                  <Select
                    value={objectToAdd}
                    onChange={(event) => setObjectToAdd(event.target.value)}
                    className="h-9 w-64"
                  >
                    <option value="">选择要加入的记忆</option>
                    {(objects.data?.items ?? [])
                      .filter(
                        (object) =>
                          !(items.data?.items ?? []).some((item) => item.object_id === object.object_id),
                      )
                      .map((object) => (
                        <option key={object.object_id} value={object.object_id}>
                          {object.title}（{object.object_type}）
                        </option>
                      ))}
                  </Select>
                  <Button
                    size="sm"
                    disabled={!objectToAdd}
                    onClick={() =>
                      run(async () => {
                        await api.addToCollection(selected.collection_id, objectToAdd);
                        setObjectToAdd("");
                      }, "已加入集合")
                    }
                  >
                    加入
                  </Button>
                </div>
              </div>

              {items.data?.items.length === 0 ? (
                <Empty title="集合还是空的" hint="从右上角选择记忆加入" />
              ) : null}

              <div className="space-y-2">
                {(items.data?.items ?? []).map((item) => (
                  <div
                    key={item.object_id}
                    className="flex items-center justify-between gap-3 rounded-lg border border-slate-100 px-3 py-2"
                  >
                    <Link href={`/memories/${item.object_id}`} className="min-w-0 flex-1">
                      <p className="truncate text-sm text-ink hover:text-primary-strong">{item.title}</p>
                      <p className="mt-0.5 flex flex-wrap items-center gap-2 text-[10px] text-ink-faint">
                        <Badge>{item.object_type}</Badge>
                        <span>{item.space_name ?? "未知空间"}</span>
                        <span>v{item.current_version_no}</span>
                        {((item.tags as string[]) ?? []).slice(0, 3).map((tag) => (
                          <Badge key={tag}>{tag}</Badge>
                        ))}
                      </p>
                    </Link>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() =>
                        run(
                          () => api.removeFromCollection(selected.collection_id, item.object_id),
                          "已移出集合",
                        )
                      }
                    >
                      移出
                    </Button>
                  </div>
                ))}
              </div>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
