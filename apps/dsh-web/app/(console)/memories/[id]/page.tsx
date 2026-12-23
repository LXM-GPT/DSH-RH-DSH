"use client";

import { useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { api, downloadAsset, ApiError } from "@/lib/api";
import { AssetPreview } from "@/components/asset-preview";
import { useAsync } from "@/lib/use-async";
import { Badge, Button, Card, Empty, Field, Input, SectionTitle, Select, Textarea } from "@/components/ui";

export default function MemoryDetailPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const memory = useAsync(() => api.object(id), [id]);
  const versions = useAsync(() => api.versions(id), [id]);
  const provenance = useAsync(() => api.provenance(id), [id]);
  const relations = useAsync(() => api.relations(id), [id]);
  const backlinks = useAsync(() => api.backlinks(id), [id]);
  const snapshots = useAsync(() => api.snapshots(id), [id]);
  const spaces = useAsync(() => api.spaces(), []);
  const principals = useAsync(() => api.principals(), []);
  const assets = useAsync(() => api.assets(id), [id]);
  const proposals = useAsync(() => api.proposals(id), [id]);
  const collections = useAsync(() => api.collections(), []);

  const [content, setContent] = useState("");
  const [summary, setSummary] = useState("");
  const [publishSpace, setPublishSpace] = useState("");
  const [transferTo, setTransferTo] = useState("");
  const [proposalTitle, setProposalTitle] = useState("");
  const [proposalContent, setProposalContent] = useState("");
  const [collectionId, setCollectionId] = useState("");
  const [enrichment, setEnrichment] = useState<any>(null);
  const [duplicates, setDuplicates] = useState<any>(null);
  const [snapshotLabel, setSnapshotLabel] = useState("");
  const [diff, setDiff] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [deletion, setDeletion] = useState<any>(null);

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setError(null);
    setMessage(null);
    try {
      await fn();
      setMessage(ok);
      await Promise.all([
        memory.reload(),
        versions.reload(),
        provenance.reload(),
        relations.reload(),
        backlinks.reload(),
        collections.reload(),
        snapshots.reload(),
        proposals.reload(),
      ]);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message}（${err.code}）` : "操作失败");
    }
  };

  if (memory.loading) return <p className="text-sm text-ink-soft">加载中…</p>;
  if (memory.error || !memory.data) return <Empty title="无法访问该记忆" hint={memory.error ?? undefined} />;

  const item = memory.data;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <button onClick={() => router.back()} className="text-xs text-ink-soft hover:text-primary-strong">
            ← 返回列表
          </button>
          <h1 className="mt-2 text-xl font-semibold text-ink">{item.title}</h1>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Badge tone="info">{item.object_type}</Badge>
            <Badge tone={item.status === "ACTIVE" ? "success" : "warning"}>{item.status}</Badge>
            <span className="text-xs text-ink-faint">v{item.current_version_no}</span>
            {((item.tags as string[]) ?? []).map((tag) => (
              <Badge key={tag}>{tag}</Badge>
            ))}
            <span className="font-mono text-[10px] text-ink-faint">{item.object_id}</span>
          </div>
        </div>
        <div className="flex gap-2">
          <Button
            size="sm"
            variant={item.pinned ? "primary" : "secondary"}
            onClick={() => run(() => (item.pinned ? api.unpin(id) : api.pin(id)), item.pinned ? "已取消收藏" : "已加入收藏")}
          >
            ★ {item.pinned ? "已收藏" : "收藏"}
          </Button>
          {item.status === "ARCHIVED" ? (
            <Button size="sm" onClick={() => run(() => api.restoreObject(id), "已恢复为活跃状态")}>
              恢复记忆
            </Button>
          ) : null}
          <Button
            variant="secondary"
            size="sm"
            onClick={() => run(() => api.project(id), "检索投影已重建")}
          >
            重建投影
          </Button>
          <Button
            variant="secondary"
            size="sm"
            onClick={() =>
              run(
                () =>
                  api.transform(id, { run_type: "SUMMARIZE", provider: "internal", output_ref: `summary:${Date.now()}` }),
                "已登记一次转换运行",
              )
            }
          >
            登记摘要转换
          </Button>
        </div>
      </div>

      {message ? <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">{message}</p> : null}
      {error ? <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <SectionTitle title="当前版本内容" desc={`crypto hash ${String(item.content_hash).slice(0, 12)}…`} />
          <pre className="scroll-thin mt-3 max-h-64 overflow-auto rounded-lg bg-slate-50 p-3 text-xs text-ink">
            {JSON.stringify(item.content, null, 2)}
          </pre>
        </Card>

        <Card>
          <SectionTitle title="追加新版本" desc="对象内容不变，新版本保留历史" />
          <div className="mt-3 space-y-3">
            <Field label="新内容">
              <Textarea rows={4} value={content} onChange={(e) => setContent(e.target.value)} />
            </Field>
            <Field label="变更说明">
              <Input value={summary} onChange={(e) => setSummary(e.target.value)} placeholder="可选" />
            </Field>
            <Button
              disabled={!content.trim()}
              onClick={() =>
                run(async () => {
                  await api.updateObject(id, { content: { text: content }, change_summary: summary || null });
                  setContent("");
                  setSummary("");
                }, "已追加新版本")
              }
            >
              提交版本
            </Button>
          </div>
        </Card>

        <Card>
          <SectionTitle title="发布到其他空间" desc="创建独立副本并保留 DERIVED_FROM 关系" />
          <div className="mt-3 space-y-3">
            <Field label="目标空间">
              <Select value={publishSpace} onChange={(e) => setPublishSpace(e.target.value)}>
                <option value="">选择空间</option>
                {spaces.data?.items
                  .filter((space) => space.space_id !== item.space_id)
                  .map((space) => (
                    <option key={space.space_id} value={space.space_id}>
                      {space.name}（{space.space_type}）
                    </option>
                  ))}
              </Select>
            </Field>
            <Button
              disabled={!publishSpace}
              variant="secondary"
              onClick={() => run(() => api.publish(id, publishSpace), "已发布到目标空间")}
            >
              发布副本
            </Button>
          </div>
        </Card>

        <Card>
          <SectionTitle title="内容整理" desc="D12：规范化文本、提取标签与摘要、检查重复内容" />
          <div className="mt-3 space-y-2">
            <div className="flex gap-2">
              <Button
                size="sm"
                onClick={() =>
                  run(async () => {
                    setEnrichment(await api.enrich(id));
                  }, "内容整理完成")
                }
              >
                整理内容
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() =>
                  run(async () => {
                    setDuplicates(await api.duplicates(id));
                  }, "重复检查完成")
                }
              >
                检查重复
              </Button>
            </div>
            {enrichment ? (
              <div className="rounded-lg bg-slate-50 p-3 text-xs">
                <p className="text-ink">新增标签：{(enrichment.added_tags as string[]).join("、") || "无"}</p>
                <p className="mt-1 text-ink-soft">摘要：{enrichment.summary}</p>
              </div>
            ) : null}
            {duplicates ? (
              <div className="rounded-lg bg-slate-50 p-3 text-xs">
                <p className="text-ink">同内容的其他对象：{duplicates.items.length} 条</p>
                {(duplicates.items as any[]).map((item) => (
                  <p key={item.object_id} className="mt-1 text-ink-soft">
                    {item.title}
                  </p>
                ))}
              </div>
            ) : null}
          </div>
        </Card>

        <Card>
          <SectionTitle title="附件" desc="D13：Base64 上传到本地存储，按内容哈希去重" />
          <div className="mt-3 space-y-2">
            <label className="inline-flex cursor-pointer items-center justify-center rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-ink hover:border-primary hover:text-primary-strong">
              上传附件
              <input
                type="file"
                className="hidden"
                onChange={async (event) => {
                  const file = event.target.files?.[0];
                  if (!file) return;
                  const dataUrl = await new Promise<string>((resolve) => {
                    const reader = new FileReader();
                    reader.onload = () => resolve(String(reader.result));
                    reader.readAsDataURL(file);
                  });
                  const base64 = dataUrl.split(",")[1] ?? "";
                  await run(
                    () =>
                      api.uploadAsset(id, {
                        filename: file.name,
                        mime_type: file.type || "application/octet-stream",
                        content_base64: base64,
                      }),
                    "附件已上传",
                  );
                  await assets.reload();
                  event.target.value = "";
                }}
              />
            </label>
            {assets.data?.items.length === 0 ? <p className="text-xs text-ink-faint">暂无附件</p> : null}
            {(assets.data?.items ?? []).map((asset) => (
              <div key={asset.asset_id} className="rounded-lg border border-slate-100 px-3 py-2 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-ink">{asset.filename || String(asset.object_key).split("/").pop()}</span>
                  <div className="flex shrink-0 items-center gap-2">
                    <Badge tone="info">{asset.media_kind ?? "FILE"}</Badge>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={async () => {
                        const blob = await downloadAsset(asset.asset_id);
                        const url = URL.createObjectURL(blob);
                        const link = document.createElement("a");
                        link.href = url;
                        link.download = asset.filename ?? "asset";
                        link.click();
                        URL.revokeObjectURL(url);
                      }}
                    >
                      下载
                    </Button>
                  </div>
                </div>
                <p className="mt-1 text-[10px] text-ink-faint">
                  {asset.mime_type} · {String(asset.byte_size)} B
                  {assetMetaSummary(asset) ? ` · ${assetMetaSummary(asset)}` : ""}
                </p>
                <AssetPreview
                  assetId={String(asset.asset_id)}
                  mimeType={asset.mime_type ? String(asset.mime_type) : null}
                  filename={String(asset.filename ?? asset.object_key ?? "asset")}
                />
              </div>
            ))}
          </div>
        </Card>

        <Card>
          <SectionTitle title="变更提议" desc="D4：Agent 提出建议，管理者批准后才生成新版本" />
          <div className="mt-3 space-y-2">
            {proposals.data?.items.length === 0 ? <p className="text-xs text-ink-faint">暂无提议</p> : null}
            {(proposals.data?.items ?? []).map((proposal) => (
              <div key={proposal.proposal_id} className="rounded-lg border border-slate-100 px-3 py-2 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-ink">{proposal.title || "（沿用原标题）"}</span>
                  <Badge
                    tone={
                      proposal.status === "APPROVED"
                        ? "success"
                        : proposal.status === "REJECTED"
                          ? "danger"
                          : "warning"
                    }
                  >
                    {proposal.status}
                  </Badge>
                </div>
                <p className="mt-1 text-ink-faint">{proposal.change_summary || "无变更说明"}</p>
                {proposal.status === "PENDING" ? (
                  <div className="mt-2 flex gap-2">
                    <Button
                      size="sm"
                      onClick={() =>
                        run(
                          () => api.decideProposal(proposal.proposal_id, { approve: true, note: "控制台批准" }),
                          "提议已批准并生成新版本",
                        )
                      }
                    >
                      批准
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() =>
                        run(
                          () => api.decideProposal(proposal.proposal_id, { approve: false, note: "控制台驳回" }),
                          "提议已驳回",
                        )
                      }
                    >
                      驳回
                    </Button>
                  </div>
                ) : null}
              </div>
            ))}
            <div className="space-y-2 rounded-lg border border-dashed border-slate-200 p-3">
              <Input
                placeholder="提议标题（可选）"
                value={proposalTitle}
                onChange={(e) => setProposalTitle(e.target.value)}
                className="h-8 text-xs"
              />
              <Textarea
                rows={2}
                placeholder="提议的新内容"
                value={proposalContent}
                onChange={(e) => setProposalContent(e.target.value)}
              />
              <Button
                size="sm"
                onClick={() =>
                  run(async () => {
                    if (!proposalContent.trim()) {
                      throw new ApiError(422, "EMPTY_PROPOSAL", "提议内容不能为空");
                    }
                    await api.proposeChange(id, {
                      title: proposalTitle || undefined,
                      content: proposalContent,
                      change_summary: "控制台提议",
                    });
                    setProposalTitle("");
                    setProposalContent("");
                  }, "变更提议已提交")
                }
              >
                提交提议
              </Button>
            </div>
          </div>
        </Card>

        <Card>
          <SectionTitle title="所有权转移" desc="仅所有者可操作，转移后原所有者失去访问" />
          <div className="mt-3 space-y-3">
            <Field label="目标主体">
              <Select value={transferTo} onChange={(e) => setTransferTo(e.target.value)}>
                <option value="">选择主体</option>
                {principals.data?.items
                  .filter((principal) => principal.principal_id !== item.owner_principal_id)
                  .map((principal) => (
                    <option key={principal.principal_id} value={principal.principal_id}>
                      {principal.display_name}（{principal.principal_type}）
                    </option>
                  ))}
              </Select>
            </Field>
            <Button
              variant="secondary"
              size="sm"
              disabled={!transferTo}
              onClick={() => run(() => api.transferObject(id, transferTo, "控制台转移"), "所有权已转移")}
            >
              转移所有权
            </Button>
          </div>
        </Card>

        <Card>
          <SectionTitle title="彻底删除" desc="四阶段流程：请求 → 计划 → 执行 → 验证" />
          <div className="mt-3 space-y-2">
            <Button
              variant="danger"
              size="sm"
              onClick={async () => {
                setError(null);
                try {
                  const request = await api.createDeletion({
                    target_kind: "OBJECT",
                    target_id: id,
                    reason: "用户在控制台发起擦除",
                  });
                  setDeletion(request);
                  setMessage("删除请求已创建");
                } catch (err) {
                  setError(err instanceof ApiError ? err.message : "创建删除请求失败");
                }
              }}
            >
              1. 创建删除请求
            </Button>
            {deletion ? (
              <div className="space-y-2 rounded-lg bg-slate-50 p-3 text-xs">
                <p className="font-mono text-[10px] text-ink-faint">{deletion.request_id}</p>
                <div className="flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() =>
                      run(async () => {
                        const planned = await api.planDeletion(deletion.request_id);
                        setDeletion({ ...deletion, ...planned });
                      }, "已生成删除计划")
                    }
                  >
                    2. 生成计划
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() =>
                      run(async () => {
                        const executed = await api.executeDeletion(deletion.request_id);
                        setDeletion({ ...deletion, ...executed });
                      }, "已执行删除")
                    }
                  >
                    3. 执行删除
                  </Button>
                  <Button
                    size="sm"
                    onClick={() =>
                      run(async () => {
                        const verified = await api.verifyDeletion(deletion.request_id);
                        setDeletion({ ...deletion, ...verified });
                      }, "验证完成")
                    }
                  >
                    4. 验证擦除
                  </Button>
                </div>
                {deletion.result ? <p className="text-ink">验证结果：{deletion.result}</p> : null}
              </div>
            ) : null}
          </div>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card>
          <SectionTitle title="版本历史" desc="回滚不删除历史，旧内容会成为新版本" />
          <div className="mt-3 space-y-2">
            {versions.data?.items.map((version) => (
              <div key={version.version_id} className="rounded-lg border border-slate-100 px-3 py-2 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-ink">v{version.version_no}</span>
                  <div className="flex items-center gap-2">
                    <span className="text-ink-faint">{new Date(version.created_at).toLocaleString("zh-CN")}</span>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() =>
                        run(() => api.rollback(id, version.version_no), `已回滚到 v${version.version_no}`)
                      }
                    >
                      回滚
                    </Button>
                  </div>
                </div>
                <p className="mt-1 text-ink-soft">{version.change_summary || "无变更说明"}</p>
                <p className="mt-1 font-mono text-[10px] text-ink-faint">{String(version.content_hash).slice(0, 20)}…</p>
              </div>
            ))}
            {versions.data && versions.data.items.length > 1 ? (
              <Button
                size="sm"
                variant="secondary"
                onClick={async () => {
                  try {
                    const result = await api.diffVersions(id, 1, Number(item.current_version_no));
                    setDiff(String(result.diff || "两个版本内容一致"));
                  } catch (err) {
                    setError(err instanceof ApiError ? err.message : "对比失败");
                  }
                }}
              >
                对比 v1 与当前版本
              </Button>
            ) : null}
            {diff ? (
              <pre className="scroll-thin max-h-52 overflow-auto rounded-lg bg-slate-50 p-3 text-[11px] text-ink">
                {diff}
              </pre>
            ) : null}
          </div>
        </Card>

        <Card>
          <SectionTitle title="快照" desc="记录当前版本，随时一键恢复" />
          <div className="mt-3 space-y-2">
            <div className="flex gap-2">
              <Input
                value={snapshotLabel}
                onChange={(e) => setSnapshotLabel(e.target.value)}
                placeholder="快照备注，可选"
              />
              <Button
                size="sm"
                onClick={() =>
                  run(async () => {
                    await api.createSnapshot(id, snapshotLabel || undefined);
                    setSnapshotLabel("");
                  }, "快照已创建")
                }
              >
                创建快照
              </Button>
            </div>
            {snapshots.data?.items.length === 0 ? <p className="text-xs text-ink-faint">暂无快照</p> : null}
            {snapshots.data?.items.map((snapshot) => (
              <div key={snapshot.snapshot_id} className="rounded-lg border border-slate-100 px-3 py-2 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-ink">v{snapshot.version_no}</span>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => run(() => api.restoreSnapshot(snapshot.snapshot_id), "已从快照恢复")}
                  >
                    恢复
                  </Button>
                </div>
                <p className="mt-1 text-ink-soft">{snapshot.label || "无备注"}</p>
              </div>
            ))}
          </div>
        </Card>

        <Card>
          <SectionTitle title="来源溯源" />
          <div className="mt-3 space-y-2">
            {provenance.data?.items.map((record) => (
              <div key={record.provenance_id} className="rounded-lg border border-slate-100 px-3 py-2 text-xs">
                <div className="flex items-center justify-between">
                  <Badge tone="info">{record.source_type}</Badge>
                  <span className="text-ink-faint">v{record.version_no}</span>
                </div>
                <p className="mt-1 break-all text-ink-soft">{record.source_ref || "无来源引用"}</p>
                <p className="mt-1 text-[10px] text-ink-faint">
                  {new Date(record.recorded_at).toLocaleString("zh-CN")}
                  {record.confidence != null ? ` · 置信度 ${record.confidence}` : ""}
                </p>
              </div>
            ))}
          </div>
        </Card>

        <Card>
          <SectionTitle title="关系" />
          <div className="mt-3 space-y-2">
            {relations.data?.items.length === 0 ? <p className="text-xs text-ink-faint">暂无关系</p> : null}
            {relations.data?.items.map((relation) => (
              <div key={relation.relation_id} className="rounded-lg border border-slate-100 px-3 py-2 text-xs">
                <Badge>{relation.relation_type}</Badge>
                <p className="mt-1 text-ink-soft">
                  {relation.from_title} → {relation.to_title}
                </p>
              </div>
            ))}
          </div>
        </Card>

        <Card>
          <SectionTitle title="反链" desc="指向当前记忆的其他对象（含不可见来源计数）" />
          <div className="mt-3 space-y-2">
            {backlinks.data?.items.length === 0 ? <p className="text-xs text-ink-faint">暂无反链</p> : null}
            {(backlinks.data?.items ?? []).map((item) => (
              <Link
                key={item.relation_id}
                href={`/memories/${item.object_id}`}
                className="block rounded-lg border border-slate-100 px-3 py-2 text-xs transition hover:border-primary/50"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-medium text-ink">{item.title}</span>
                  <Badge tone="info">{item.relation_type}</Badge>
                </div>
                <p className="mt-1 text-[10px] text-ink-faint">
                  {item.object_type} · {new Date(item.created_at).toLocaleString("zh-CN")}
                </p>
              </Link>
            ))}
            {backlinks.data?.hidden ? (
              <p className="text-[10px] text-ink-faint">另有 {backlinks.data.hidden} 条来源无权查看</p>
            ) : null}
          </div>
        </Card>

        <Card>
          <SectionTitle title="加入集合" desc="把这条记忆编入主题集合，便于按主题复用" />
          <div className="mt-3 space-y-3">
            <Field label="目标集合">
              <Select value={collectionId} onChange={(event) => setCollectionId(event.target.value)}>
                <option value="">选择集合</option>
                {(collections.data?.items ?? []).map((collection) => (
                  <option key={collection.collection_id} value={collection.collection_id}>
                    {collection.name}（{collection.item_count} 条）
                  </option>
                ))}
              </Select>
            </Field>
            <Button
              size="sm"
              disabled={!collectionId}
              onClick={() => run(() => api.addToCollection(collectionId, id), "已加入集合")}
            >
              加入集合
            </Button>
            <p className="text-[10px] text-ink-faint">
              没有合适的集合？到左侧导航「集合」页新建一个。
            </p>
          </div>
        </Card>
      </div>
    </div>
  );
}

function assetMetaSummary(asset: Record<string, any>): string {
  const meta = (asset.metadata ?? {}) as Record<string, any>;
  const parts: string[] = [];
  if (meta.width && meta.height) parts.push(`${meta.width}×${meta.height}`);
  if (meta.duration_seconds) parts.push(`${meta.duration_seconds}s`);
  if (meta.sample_rate_hz) parts.push(`${meta.sample_rate_hz} Hz`);
  if (meta.pages) parts.push(`${meta.pages} 页`);
  if (meta.lines) parts.push(`${meta.lines} 行`);
  return parts.join(" · ");
}
