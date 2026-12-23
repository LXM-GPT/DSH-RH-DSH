"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Button, Card, Empty, Field, Input, SectionTitle, Select } from "@/components/ui";

export default function SpacesPage() {
  const spaces = useAsync(() => api.spaces(), []);
  const tree = useAsync(() => api.spaceTree(), []);
  const [name, setName] = useState("");
  const [type, setType] = useState("PRIVATE");
  const [parentId, setParentId] = useState("");
  const [description, setDescription] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [expanded, setExpanded] = useState<string | null>(null);
  const members = useAsync(
    () => (expanded ? api.members(expanded) : Promise.resolve({ items: [] })),
    [expanded],
  );
  const [memberId, setMemberId] = useState("");
  const [memberRole, setMemberRole] = useState("VIEWER");
  const [migrateSource, setMigrateSource] = useState<string | null>(null);
  const [migrateTarget, setMigrateTarget] = useState("");

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await api.createSpace({
        space_type: type,
        name,
        description: description || null,
        parent_space_id: parentId || null,
      });
      setName("");
      setDescription("");
      setParentId("");
      setMessage("空间已创建");
      await Promise.all([spaces.reload(), tree.reload()]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "创建失败");
    } finally {
      setBusy(false);
    }
  }

  async function addMember(spaceId: string) {
    setError(null);
    try {
      await api.addMember(spaceId, { principal_id: memberId.trim(), role: memberRole });
      setMemberId("");
      await members.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "添加成员失败");
    }
  }

  async function migrate(spaceId: string) {
    setError(null);
    setMessage(null);
    try {
      const result = await api.migrateSpace(spaceId, migrateTarget);
      setMessage(`已迁移 ${result.moved_objects} 条记忆`);
      setMigrateSource(null);
      setMigrateTarget("");
      await spaces.reload();
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message}（${err.code}）` : "迁移失败");
    }
  }

  async function removeSpace(spaceId: string, spaceName: string) {
    if (!window.confirm(`确认删除空间「${spaceName}」？空间必须已清空活动记忆，删除后不可再写入。`)) return;
    setError(null);
    setMessage(null);
    try {
      await api.deleteSpace(spaceId);
      setMessage("空间已删除");
      await Promise.all([spaces.reload(), tree.reload()]);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message}（${err.code}）` : "删除失败");
    }
  }

  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_360px]">
      <div className="space-y-4">
        <SectionTitle title="记忆空间" desc="私人、项目、共享与组织四类空间的可见范围由 RLS 强制" />
        <Card>
          <SectionTitle title="空间层级" desc="parent_space_id 组成树；子空间沿用父空间的可读范围" />
          <div className="mt-3 space-y-1">
            {(tree.data?.flat ?? []).length === 0 ? (
              <p className="text-xs text-ink-faint">暂无层级数据</p>
            ) : (
              (tree.data?.flat ?? []).map((item: any) => (
                <div
                  key={item.space_id}
                  className="flex items-center justify-between rounded-md px-2 py-1 text-xs hover:bg-slate-50"
                  style={{ paddingLeft: 8 + Number(item.depth ?? 0) * 18 }}
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <span className="text-ink-faint">{item.depth === 0 ? "•" : "└"}</span>
                    <span className="truncate font-medium text-ink">{item.name}</span>
                    <Badge tone="neutral">{item.space_type}</Badge>
                  </span>
                  <span className="shrink-0 text-ink-faint">{item.object_count} 条</span>
                </div>
              ))
            )}
          </div>
        </Card>
        {spaces.data?.items.length === 0 && !spaces.loading ? (
          <Empty title="暂无空间" hint="在右侧创建第一个空间" />
        ) : null}
        <div className="space-y-3">
          {spaces.data?.items.map((space) => (
            <Card key={space.space_id}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-semibold text-ink">{space.name}</h3>
                    <Badge tone="info">{space.space_type}</Badge>
                    <Badge tone={space.status === "ACTIVE" ? "success" : "warning"}>{space.status}</Badge>
                  </div>
                  <p className="mt-1 text-xs text-ink-soft">{space.description || "无描述"}</p>
                  <p className="mt-2 font-mono text-[10px] text-ink-faint">{space.space_id}</p>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-xs text-ink-soft">{space.object_count} 条记忆</span>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => setExpanded(expanded === space.space_id ? null : space.space_id)}
                  >
                    成员
                  </Button>
                  {space.status === "ACTIVE" ? (
                    <>
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => {
                          setMigrateSource(migrateSource === space.space_id ? null : space.space_id);
                          setMigrateTarget("");
                        }}
                      >
                        迁移
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={async () => {
                          await api.archiveSpace(space.space_id, "控制台归档");
                          spaces.reload();
                        }}
                      >
                        归档
                      </Button>
                    </>
                  ) : null}
                  <Button size="sm" variant="ghost" onClick={() => removeSpace(space.space_id, space.name)}>
                    删除
                  </Button>
                </div>
              </div>

              {migrateSource === space.space_id ? (
                <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg bg-amber-50 px-3 py-2">
                  <span className="text-xs text-amber-800">把全部活动记忆迁移到：</span>
                  <Select
                    value={migrateTarget}
                    onChange={(e) => setMigrateTarget(e.target.value)}
                    className="h-9 w-52"
                  >
                    <option value="">选择目标空间</option>
                    {(spaces.data?.items ?? [])
                      .filter((item) => item.space_id !== space.space_id && item.status === "ACTIVE")
                      .map((item) => (
                        <option key={item.space_id} value={item.space_id}>
                          {item.name}（{item.object_count} 条）
                        </option>
                      ))}
                  </Select>
                  <Button size="sm" disabled={!migrateTarget} onClick={() => migrate(space.space_id)}>
                    确认迁移
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setMigrateSource(null)}>
                    取消
                  </Button>
                </div>
              ) : null}

              {expanded === space.space_id ? (
                <div className="mt-4 space-y-3 rounded-lg bg-slate-50 p-4">
                  <div className="space-y-1">
                    {members.data?.items.map((member) => (
                      <div key={member.principal_id} className="flex items-center justify-between text-xs">
                        <span className="text-ink">{member.display_name}</span>
                        <span className="text-ink-faint">{member.role}</span>
                      </div>
                    ))}
                    {members.data?.items.length === 0 ? <p className="text-xs text-ink-faint">没有成员</p> : null}
                  </div>
                  <div className="flex gap-2">
                    <Input
                      placeholder="Principal ID"
                      value={memberId}
                      onChange={(e) => setMemberId(e.target.value)}
                      className="h-9"
                    />
                    <Select value={memberRole} onChange={(e) => setMemberRole(e.target.value)} className="h-9 w-36">
                      <option value="VIEWER">VIEWER</option>
                      <option value="EDITOR">EDITOR</option>
                      <option value="ADMIN">ADMIN</option>
                    </Select>
                    <Button size="sm" onClick={() => addMember(space.space_id)}>
                      添加
                    </Button>
                  </div>
                </div>
              ) : null}
            </Card>
          ))}
        </div>
      </div>

      <Card className="h-fit">
        <SectionTitle title="新建空间" desc="私人空间只有自己可见" />
        <form className="mt-4 space-y-3" onSubmit={create}>
          <Field label="名称">
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="例如 工作记忆" required />
          </Field>
          <Field label="类型">
            <Select value={type} onChange={(e) => setType(e.target.value)}>
              <option value="PRIVATE">PRIVATE · 私人</option>
              <option value="PROJECT">PROJECT · 项目</option>
              <option value="SHARED">SHARED · 共享</option>
              <option value="ORGANIZATION">ORGANIZATION · 组织</option>
            </Select>
          </Field>
          <Field label="描述">
            <Input value={description} onChange={(e) => setDescription(e.target.value)} placeholder="可选" />
          </Field>
          <Field label="上级空间" hint="可选；子空间会出现在层级树中">
            <Select value={parentId} onChange={(e) => setParentId(e.target.value)}>
              <option value="">无（根空间）</option>
              {(spaces.data?.items ?? []).map((item) => (
                <option key={item.space_id} value={item.space_id}>
                  {item.name}（{item.space_type}）
                </option>
              ))}
            </Select>
          </Field>
          {error ? <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}
          {message ? <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">{message}</p> : null}
          <Button type="submit" className="w-full" disabled={busy}>
            创建空间
          </Button>
        </form>
      </Card>
    </div>
  );
}
