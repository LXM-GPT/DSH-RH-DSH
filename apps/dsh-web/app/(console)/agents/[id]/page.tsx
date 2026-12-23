"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Button, Card, Empty, SectionTitle } from "@/components/ui";

type MapNode = {
  object_id: string;
  title: string;
  object_type: string;
  tags: string[];
  updated_at: string;
  degree: number;
  granted: boolean;
};

type MapEdge = { from: string; to: string; relation_type: string };

const TYPE_COLORS: Record<string, string> = {
  NOTE: "#a3e635",
  FACT: "#60a5fa",
  PREFERENCE: "#c084fc",
  EXPERIENCE: "#f87171",
  INSIGHT: "#fbbf24",
  DECISION: "#34d399",
  TASK: "#2dd4bf",
  RELATION: "#f472b6",
};

function colorOf(type: string) {
  return TYPE_COLORS[type] || "#94a3b8";
}

function buildScene(nodes: MapNode[], edges: MapEdge[]) {
  const groups = new Map<string, MapNode[]>();
  for (const node of nodes) {
    const key = node.object_type || "NOTE";
    groups.set(key, [...(groups.get(key) ?? []), node]);
  }
  const positions = new Map<string, { x: number; y: number }>();
  const spokes: { from: string; to: string }[] = [];
  const types = [...groups.keys()];

  types.forEach((type, ci) => {
    const list = groups.get(type) ?? [];
    const angle = types.length === 1 ? 0 : (ci / types.length) * Math.PI * 2 - Math.PI / 2;
    const spread = types.length === 1 ? 0 : 260 + (ci % 2) * 60;
    const cx = Math.cos(angle) * spread;
    const cy = Math.sin(angle) * spread * 0.7;
    const hub = [...list].sort((a, b) => b.degree - a.degree)[0];
    positions.set(hub.object_id, { x: cx, y: cy });
    const others = list.filter((item) => item.object_id !== hub.object_id);
    others.forEach((item, index) => {
      const ring = 1 + Math.floor(index / 14);
      const slot = index % 14;
      const a = (slot / 14) * Math.PI * 2 + ring * 0.38 + ci * 0.6;
      const radius = 28 * ring + ((index * 13) % 11);
      positions.set(item.object_id, {
        x: cx + Math.cos(a) * radius,
        y: cy + Math.sin(a) * radius * 0.9,
      });
      spokes.push({ from: hub.object_id, to: item.object_id });
    });
  });

  const links = edges.filter(
    (edge) => positions.has(edge.from) && positions.has(edge.to),
  );
  return { positions, spokes, links };
}

function ago(value?: string | null) {
  if (!value) return "暂无";
  const diff = Date.now() - new Date(value).getTime();
  const minutes = Math.round(diff / 60000);
  if (minutes < 1) return "刚刚";
  if (minutes < 60) return `${minutes} 分钟前`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} 小时前`;
  return `${Math.round(hours / 24)} 天前`;
}

export default function AgentObservatoryPage() {
  const params = useParams<{ id: string }>();
  const agentId = params?.id ?? "";
  const observatory = useAsync(() => api.agentObservatory(agentId), [agentId]);
  const map = useAsync(() => api.agentMemoryMap(agentId), [agentId]);

  const [scale, setScale] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [hover, setHover] = useState<{ node: MapNode; x: number; y: number } | null>(null);
  const [selected, setSelected] = useState<MapNode | null>(null);
  const [detail, setDetail] = useState<
    { state: "loading" | "granted" | "denied" | "error"; object?: any; message?: string } | null
  >(null);
  const svgRef = useRef<SVGSVGElement | null>(null);
  const surfaceRef = useRef<HTMLDivElement | null>(null);
  const dragRef = useRef<{ startX: number; startY: number; panX: number; panY: number; moved: number } | null>(null);

  const nodes: MapNode[] = map.data?.nodes ?? [];
  const edges: MapEdge[] = map.data?.edges ?? [];
  const scene = useMemo(() => buildScene(nodes, edges), [nodes, edges]);

  useEffect(() => {
    const element = svgRef.current;
    if (!element) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      setScale((value) => Math.min(4, Math.max(0.35, value * (event.deltaY > 0 ? 0.92 : 1.08))));
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  }, []);

  async function openMemory(node: MapNode) {
    setSelected(node);
    setDetail({ state: "loading" });
    try {
      const data = await api.agentMemory(agentId, node.object_id);
      setDetail({ state: "granted", object: data.object });
    } catch (err) {
      if (err instanceof ApiError && err.constraint === "PERSONA-GRANT-REQUIRED") {
        setDetail({ state: "denied", message: err.message });
      } else {
        setDetail({
          state: "error",
          message: err instanceof ApiError ? `${err.message}（${err.code}）` : "读取失败",
        });
      }
    }
  }

  const stats = observatory.data ?? {};
  const longTerm = Math.max(0, Number(stats.object_count ?? 0) - Number(stats.daily_count ?? 0));
  const categories: Array<{ object_type: string; count: number }> = stats.categories ?? [];
  const maxCategory = Math.max(1, ...categories.map((item) => Number(item.count)));
  const grants: any[] = stats.recent_grants ?? [];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link href="/agents" className="text-xs text-ink-soft hover:text-primary-strong">
            ← 返回 AI 记忆观察室
          </Link>
          <div className="mt-2 flex items-center gap-2">
            <h1 className="text-xl font-semibold text-ink">{stats.display_name ?? "Agent"}</h1>
            <Badge tone={stats.principal_status === "ACTIVE" ? "success" : "warning"}>
              {stats.principal_status ?? "ACTIVE"}
            </Badge>
            <Badge tone="neutral">只读元数据</Badge>
          </div>
          <p className="mt-1 text-xs text-ink-faint">
            Agent ID {agentId.slice(0, 8)}… · 首次授权 {stats.owner_since ? new Date(stats.owner_since).toLocaleDateString("zh-CN") : "—"}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              setScale(1);
              setPan({ x: 0, y: 0 });
            }}
          >
            重置视图
          </Button>
          <Button variant="secondary" size="sm" onClick={() => {
            observatory.reload();
            map.reload();
          }}>
            刷新
          </Button>
        </div>
      </div>

      {observatory.error ? (
        <Card>
          <Empty title="无法访问该 Agent" hint={`${observatory.error}`} />
        </Card>
      ) : null}

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-6">
        {[
          { label: "记忆数量", value: stats.object_count ?? 0 },
          { label: "长期记忆", value: longTerm },
          { label: "每日记录", value: stats.daily_count ?? 0 },
          { label: "知识关系", value: stats.relation_count ?? 0 },
          { label: "空间数量", value: stats.space_count ?? 0 },
          { label: "分享授权", value: stats.share_grant_count ?? 0 },
        ].map((item) => (
          <Card key={item.label} className="py-3">
            <p className="text-[11px] text-ink-faint">{item.label}</p>
            <p className="mt-1 text-xl font-semibold text-ink">{item.value}</p>
          </Card>
        ))}
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
        <Card className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-ink">记忆星图</h3>
              <p className="mt-0.5 text-xs text-ink-faint">
                滚轮缩放 · 拖拽平移 · 悬停看标题 · 点击查看（未授权只显示占位提示）
              </p>
            </div>
            <span className="text-[10px] text-ink-faint">最近更新 {ago(stats.last_updated_at)}</span>
          </div>

          <div
            ref={surfaceRef}
            className="relative h-[520px] overflow-hidden rounded-2xl border border-slate-800 bg-[#070b14]"
            onPointerDown={(event) => {
              dragRef.current = {
                startX: event.clientX,
                startY: event.clientY,
                panX: pan.x,
                panY: pan.y,
                moved: 0,
              };
            }}
            onPointerMove={(event) => {
              const drag = dragRef.current;
              if (!drag) return;
              const dx = event.clientX - drag.startX;
              const dy = event.clientY - drag.startY;
              drag.moved = Math.max(drag.moved, Math.abs(dx) + Math.abs(dy));
              setPan({ x: drag.panX + dx * 1.4, y: drag.panY + dy * 1.4 });
            }}
            onPointerUp={() => {
              dragRef.current = null;
            }}
            onPointerLeave={() => {
              dragRef.current = null;
              setHover(null);
            }}
          >
            <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_20%_20%,rgba(59,130,246,0.08),transparent_40%),radial-gradient(circle_at_80%_70%,rgba(168,85,247,0.08),transparent_40%)]" />
            {map.loading ? (
              <p className="absolute inset-0 grid place-items-center text-xs text-slate-400">正在加载星图…</p>
            ) : null}
            {!map.loading && nodes.length === 0 ? (
              <p className="absolute inset-0 grid place-items-center text-xs text-slate-400">
                这个 Agent 还没有记忆
              </p>
            ) : null}

            <svg ref={svgRef} viewBox="-600 -400 1200 800" className="h-full w-full cursor-grab active:cursor-grabbing">
              <defs>
                <filter id="glow" x="-200%" y="-200%" width="400%" height="400%">
                  <feGaussianBlur stdDeviation="4" result="blur" />
                  <feMerge>
                    <feMergeNode in="blur" />
                    <feMergeNode in="SourceGraphic" />
                  </feMerge>
                </filter>
              </defs>
              <g transform={`translate(${pan.x} ${pan.y}) scale(${scale})`}>
                {scene.spokes.map((spoke, index) => {
                  const from = scene.positions.get(spoke.from);
                  const to = scene.positions.get(spoke.to);
                  if (!from || !to) return null;
                  return (
                    <line
                      key={`spoke-${index}`}
                      x1={from.x}
                      y1={from.y}
                      x2={to.x}
                      y2={to.y}
                      stroke="#64748b"
                      strokeWidth={0.5}
                      opacity={0.18}
                    />
                  );
                })}
                {scene.links.map((link, index) => {
                  const from = scene.positions.get(link.from);
                  const to = scene.positions.get(link.to);
                  if (!from || !to) return null;
                  return (
                    <line
                      key={`link-${index}`}
                      x1={from.x}
                      y1={from.y}
                      x2={to.x}
                      y2={to.y}
                      stroke="#94a3b8"
                      strokeWidth={0.7}
                      opacity={0.25}
                    />
                  );
                })}
                {nodes.map((node) => {
                  const position = scene.positions.get(node.object_id);
                  if (!position) return null;
                  const radius = 3.2 + Math.min(7.5, Math.sqrt(node.degree + 1) * 2);
                  const color = colorOf(node.object_type);
                  const isHover = hover?.node.object_id === node.object_id;
                  return (
                    <g key={node.object_id}>
                      <circle
                        cx={position.x}
                        cy={position.y}
                        r={radius * 2.4}
                        fill={color}
                        opacity={isHover ? 0.24 : 0.1}
                      />
                      <circle
                        cx={position.x}
                        cy={position.y}
                        r={radius}
                        fill={color}
                        filter={node.degree >= 3 ? "url(#glow)" : undefined}
                        opacity={node.granted ? 1 : 0.92}
                        stroke={node.granted ? "#f8fafc" : "transparent"}
                        strokeWidth={node.granted ? 0.8 : 0}
                        className="cursor-pointer"
                        onPointerEnter={(event) => {
                          const rect = surfaceRef.current?.getBoundingClientRect();
                          setHover({
                            node,
                            x: rect ? event.clientX - rect.left : 0,
                            y: rect ? event.clientY - rect.top : 0,
                          });
                        }}
                        onPointerLeave={() => setHover(null)}
                        onClick={(event) => {
                          event.stopPropagation();
                          if ((dragRef.current?.moved ?? 0) < 5) openMemory(node);
                        }}
                      />
                    </g>
                  );
                })}
              </g>
            </svg>

            {hover ? (
              <div
                className="pointer-events-none absolute z-10 max-w-[240px] rounded-lg border border-slate-700 bg-slate-900/95 px-2.5 py-1.5 text-[11px] text-slate-200 shadow-xl"
                style={{ left: Math.min(hover.x + 12, 640), top: Math.max(8, hover.y - 34) }}
              >
                <p className="truncate font-medium">{hover.node.title}</p>
                <p className="mt-0.5 text-[10px] text-slate-400">
                  {hover.node.object_type} · {hover.node.granted ? "已获 Persona 授权" : "未授权正文"}
                </p>
              </div>
            ) : null}

            <div className="absolute bottom-3 left-3 flex flex-wrap items-center gap-3 rounded-lg bg-slate-900/70 px-3 py-1.5 text-[10px] text-slate-400">
              {[...new Set(nodes.map((node) => node.object_type))].map((type) => (
                <span key={type} className="flex items-center gap-1">
                  <span className="h-2 w-2 rounded-full" style={{ background: colorOf(type) }} />
                  {type}
                </span>
              ))}
              <span className="text-slate-500">白描边 = 已授权给你</span>
            </div>
          </div>
        </Card>

        <div className="space-y-4">
          <Card className="space-y-2">
            <SectionTitle title="记忆分类统计" />
            {categories.length === 0 ? (
              <p className="text-xs text-ink-faint">暂无分类数据</p>
            ) : (
              <div className="space-y-2">
                {categories.map((item) => (
                  <div key={item.object_type}>
                    <div className="flex items-center justify-between text-[11px]">
                      <span className="flex items-center gap-1.5 text-ink-soft">
                        <span className="h-2 w-2 rounded-full" style={{ background: colorOf(item.object_type) }} />
                        {item.object_type}
                      </span>
                      <span className="text-ink-faint">{item.count}</span>
                    </div>
                    <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-100">
                      <div
                        className="h-full rounded-full"
                        style={{
                          width: `${Math.max(4, (Number(item.count) / maxCategory) * 100)}%`,
                          background: colorOf(item.object_type),
                        }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
            <p className="pt-1 text-[11px] text-ink-faint">
              最近整理：{ago(stats.last_organized_at)}
              {stats.last_job?.summary
                ? ` · ${stats.last_job.summary.spaces} 空间 / ${stats.last_job.summary.objects} 条 / 重复 ${stats.last_job.summary.duplicate_groups ?? 0} 组`
                : ""}
            </p>
          </Card>

          <Card className="space-y-2">
            <SectionTitle title="授权与分享活动" />
            {grants.length === 0 ? (
              <p className="text-xs text-ink-faint">这个 Agent 还没有对外分享任何记忆</p>
            ) : (
              <ul className="space-y-2">
                {grants.map((grant) => (
                  <li key={grant.grant_id} className="rounded-lg border border-slate-100 px-2.5 py-2 text-[11px]">
                    <p className="truncate font-medium text-ink">{grant.resource_title ?? "（已删除资源）"}</p>
                    <p className="mt-0.5 text-ink-faint">
                      {grant.permissions?.join("/")} · {grant.status === "ACTIVE" ? "生效中" : "已收回"} ·{" "}
                      {new Date(grant.created_at).toLocaleDateString("zh-CN")}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card>
            <p className="text-[11px] leading-relaxed text-ink-faint">
              你能看到这个 Agent 的存在与规模，但不能直接阅读正文。点击星图中的光点时，若它没有给你
              Persona 授权，系统会提示「此记忆尚未获得 Persona 授权。」；授权与收回都由 Agent 自己决定。
            </p>
          </Card>
        </div>
      </div>

      {selected ? (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/40 p-4" onClick={() => setSelected(null)}>
          <div
            className="max-h-[80vh] w-full max-w-xl overflow-y-auto rounded-2xl bg-white p-5 shadow-2xl"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-sm font-semibold text-ink">{selected.title}</p>
                <p className="mt-1 text-[11px] text-ink-faint">
                  {selected.object_type} · 更新 {ago(selected.updated_at)}
                </p>
              </div>
              <button className="text-xs text-ink-faint hover:text-ink" onClick={() => setSelected(null)}>
                关闭
              </button>
            </div>

            {detail?.state === "loading" ? (
              <p className="mt-4 text-xs text-ink-faint">读取中…</p>
            ) : null}

            {detail?.state === "granted" ? (
              <div className="mt-4 space-y-3">
                <Badge tone="success">已获 Persona 授权</Badge>
                <pre className="max-h-[46vh] overflow-auto whitespace-pre-wrap rounded-xl bg-slate-50 p-3 text-xs text-ink-soft">
                  {typeof detail.object?.content === "string"
                    ? detail.object.content
                    : detail.object?.content?.text ?? JSON.stringify(detail.object?.content, null, 2)}
                </pre>
                <Link
                  href={`/memories/${selected.object_id}`}
                  className="inline-block text-xs text-primary-strong hover:underline"
                >
                  在记忆对象中打开 →
                </Link>
              </div>
            ) : null}

            {detail?.state === "denied" ? (
              <div className="mt-4 space-y-2 rounded-xl bg-amber-50 p-4">
                <p className="text-sm font-medium text-amber-700">此记忆尚未获得 Persona 授权。</p>
                <p className="text-xs leading-relaxed text-amber-700/80">
                  你只能看到标题与结构。需要该 Agent 主动把这条记忆（或整个空间）分享给你，才能阅读正文；
                  授权后也可以由 Agent 自主收回。
                </p>
              </div>
            ) : null}

            {detail?.state === "error" ? (
              <p className="mt-4 rounded-xl bg-rose-50 p-3 text-xs text-rose-700">{detail.message}</p>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
