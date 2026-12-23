"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Card, Empty, SectionTitle, Select, cn } from "@/components/ui";

const TYPES = [
  "FACT",
  "PREFERENCE",
  "EVENT",
  "EXPERIENCE",
  "REFLECTION",
  "KNOWLEDGE",
  "DOCUMENT",
  "NOTE",
];

const TYPE_COLOR: Record<string, string> = {
  FACT: "#0284c7",
  PREFERENCE: "#a855f7",
  EVENT: "#f97316",
  EXPERIENCE: "#14b8a6",
  REFLECTION: "#6366f1",
  KNOWLEDGE: "#10b981",
  DOCUMENT: "#64748b",
  NOTE: "#eab308",
};

type GraphNode = {
  id: string;
  title: string;
  object_type: string;
  space_id: string;
  space_name: string | null;
  space_type: string;
  status: string;
  version_no: number;
  tags: string[];
  pinned: boolean;
  updated_at: string;
  degree: number;
  in_degree: number;
  out_degree: number;
};

type GraphEdge = {
  relation_id: string;
  source: string;
  target: string;
  relation_type: string;
  created_at: string;
};

type GraphStats = {
  nodes: number;
  edges: number;
  isolated: number;
  spaces: number;
  types: Record<string, number>;
  space_counts: Record<string, number>;
  truncated: boolean;
};

const WIDTH = 920;
const HEIGHT = 560;

/** 确定性的力导向布局：斥力 + 边收缩 + 向心力，结果只依赖输入。 */
function forceLayout(nodes: GraphNode[], edges: GraphEdge[]) {
  const count = nodes.length;
  const positions = nodes.map((_, index) => {
    const angle = (index / Math.max(count, 1)) * Math.PI * 2;
    const radius = Math.min(WIDTH, HEIGHT) * 0.33;
    return { x: WIDTH / 2 + Math.cos(angle) * radius, y: HEIGHT / 2 + Math.sin(angle) * radius };
  });
  const indexById = new Map(nodes.map((node, index) => [node.id, index]));
  const links = edges
    .map((edge) => [indexById.get(edge.source), indexById.get(edge.target)])
    .filter((pair): pair is [number, number] => pair[0] !== undefined && pair[1] !== undefined);

  const k = Math.sqrt((WIDTH * HEIGHT) / Math.max(count, 1)) * 0.62;
  const iterations = count > 120 ? 90 : 160;

  for (let step = 0; step < iterations; step += 1) {
    const dxs = new Array<number>(count).fill(0);
    const dys = new Array<number>(count).fill(0);
    for (let i = 0; i < count; i += 1) {
      for (let j = i + 1; j < count; j += 1) {
        let dx = positions[i].x - positions[j].x;
        let dy = positions[i].y - positions[j].y;
        const distance = Math.hypot(dx, dy) || 0.01;
        const force = (k * k) / distance;
        dx /= distance;
        dy /= distance;
        dxs[i] += dx * force;
        dys[i] += dy * force;
        dxs[j] -= dx * force;
        dys[j] -= dy * force;
      }
    }
    for (const [a, b] of links) {
      let dx = positions[b].x - positions[a].x;
      let dy = positions[b].y - positions[a].y;
      const distance = Math.hypot(dx, dy) || 0.01;
      const force = (distance * distance) / k;
      dx /= distance;
      dy /= distance;
      dxs[a] += dx * force;
      dys[a] += dy * force;
      dxs[b] -= dx * force;
      dys[b] -= dy * force;
    }
    const cooling = Math.max(1, (1 - step / iterations) * 14);
    for (let i = 0; i < count; i += 1) {
      dxs[i] += (WIDTH / 2 - positions[i].x) * 0.03;
      dys[i] += (HEIGHT / 2 - positions[i].y) * 0.03;
      const length = Math.hypot(dxs[i], dys[i]) || 1;
      const move = Math.min(length, cooling);
      positions[i].x = Math.min(WIDTH - 24, Math.max(24, positions[i].x + (dxs[i] / length) * move));
      positions[i].y = Math.min(HEIGHT - 24, Math.max(24, positions[i].y + (dys[i] / length) * move));
    }
  }
  return positions;
}

export default function GraphPage() {
  const router = useRouter();
  const spaces = useAsync(() => api.spaces(), []);
  const [view, setView] = useState<"graph" | "flow">("graph");
  const [spaceId, setSpaceId] = useState("");
  const [type, setType] = useState("");
  const [activeId, setActiveId] = useState<string | null>(null);

  const graph = useAsync(
    () =>
      api.graph({
        space_id: spaceId || undefined,
        object_type: type || undefined,
        limit: 200,
      }),
    [spaceId, type],
  );

  const nodes = (graph.data?.nodes ?? []) as GraphNode[];
  const edges = (graph.data?.edges ?? []) as GraphEdge[];
  const stats = graph.data?.stats as GraphStats | undefined;

  const positions = useMemo(() => forceLayout(nodes, edges), [nodes, edges]);
  const positionById = useMemo(
    () => new Map(nodes.map((node, index) => [node.id, positions[index]])),
    [nodes, positions],
  );
  const neighbors = useMemo(() => {
    const map = new Map<string, Set<string>>();
    edges.forEach((edge) => {
      if (!map.has(edge.source)) map.set(edge.source, new Set());
      if (!map.has(edge.target)) map.set(edge.target, new Set());
      map.get(edge.source)!.add(edge.target);
      map.get(edge.target)!.add(edge.source);
    });
    return map;
  }, [edges]);

  const activeNode = activeId ? nodes.find((node) => node.id === activeId) ?? null : null;
  const highlighted = activeId ? new Set([activeId, ...(neighbors.get(activeId) ?? [])]) : null;

  const flowGroups = useMemo(() => {
    const groups = new Map<string, GraphNode[]>();
    [...nodes]
      .sort((a, b) => (a.updated_at < b.updated_at ? 1 : -1))
      .forEach((node) => {
        const key = node.updated_at.slice(0, 10);
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key)!.push(node);
      });
    return [...groups.entries()];
  }, [nodes]);

  return (
    <div className="space-y-5">
      <SectionTitle
        title="记忆图谱"
        desc="节点是记忆对象，连线是关系；颜色区分类型，可切换时间流视图"
        action={
          <div className="flex items-center gap-2">
            <div className="flex rounded-lg border border-slate-200 bg-white p-1">
              {(
                [
                  ["graph", "图谱"],
                  ["flow", "流"],
                ] as const
              ).map(([value, label]) => (
                <button
                  key={value}
                  onClick={() => setView(value)}
                  className={cn(
                    "rounded-md px-3 py-1 text-xs transition",
                    view === value ? "bg-primary-soft font-medium text-primary-strong" : "text-ink-soft hover:bg-slate-50",
                  )}
                >
                  {label}
                </button>
              ))}
            </div>
            <Select value={spaceId} onChange={(event) => setSpaceId(event.target.value)} className="h-9 w-40">
              <option value="">全部空间</option>
              {spaces.data?.items.map((space) => (
                <option key={space.space_id} value={space.space_id}>
                  {space.name}
                </option>
              ))}
            </Select>
          </div>
        }
      />

      <div className="grid gap-5 xl:grid-cols-[260px_1fr]">
        <div className="space-y-4">
          <Card className="space-y-3">
            <p className="text-xs font-medium text-ink-soft">按空间过滤</p>
            <button
              onClick={() => setSpaceId("")}
              className={cn(
                "flex w-full items-center justify-between rounded-lg px-2 py-1.5 text-left text-xs transition",
                spaceId === "" ? "bg-primary-soft font-medium text-primary-strong" : "text-ink-soft hover:bg-slate-50",
              )}
            >
              <span>全部空间</span>
              <span className="text-[10px] text-ink-faint">{stats?.nodes ?? 0}</span>
            </button>
            {spaces.data?.items.map((space) => {
              const count = stats?.space_counts?.[space.name] ?? 0;
              const active = spaceId === space.space_id;
              return (
                <button
                  key={space.space_id}
                  onClick={() => setSpaceId(active ? "" : space.space_id)}
                  className={cn(
                    "flex w-full items-center justify-between rounded-lg px-2 py-1.5 text-left text-xs transition",
                    active ? "bg-primary-soft font-medium text-primary-strong" : "text-ink-soft hover:bg-slate-50",
                  )}
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <span className="h-2 w-2 shrink-0 rounded-full bg-primary" />
                    <span className="truncate">{space.name}</span>
                  </span>
                  <span className="shrink-0 text-[10px] text-ink-faint">{count}</span>
                </button>
              );
            })}
          </Card>

          <Card className="space-y-2">
            <p className="text-xs font-medium text-ink-soft">按类型过滤</p>
            <div className="flex flex-wrap gap-1.5">
              <button
                onClick={() => setType("")}
                className={cn(
                  "rounded-full px-2.5 py-1 text-[11px] transition",
                  type === "" ? "bg-ink text-white" : "bg-slate-100 text-ink-soft hover:bg-slate-200",
                )}
              >
                全部
              </button>
              {TYPES.map((item) => (
                <button
                  key={item}
                  onClick={() => setType(type === item ? "" : item)}
                  className={cn(
                    "rounded-full px-2.5 py-1 text-[11px] transition",
                    type === item ? "text-white" : "bg-slate-100 text-ink-soft hover:bg-slate-200",
                  )}
                  style={type === item ? { backgroundColor: TYPE_COLOR[item] } : undefined}
                >
                  {item}
                </button>
              ))}
            </div>
          </Card>

          <Card className="space-y-2 text-xs">
            <p className="text-xs font-medium text-ink-soft">图谱统计</p>
            <Row label="节点" value={stats?.nodes ?? 0} />
            <Row label="关系" value={stats?.edges ?? 0} />
            <Row label="孤立节点" value={stats?.isolated ?? 0} />
            <Row label="涉及空间" value={stats?.spaces ?? 0} />
            {stats?.truncated ? <p className="text-[10px] text-amber-600">已达 200 节点上限，缩小筛选范围可看全</p> : null}
          </Card>

          <Card className="space-y-2">
            <p className="text-xs font-medium text-ink-soft">类型图例</p>
            <div className="grid grid-cols-2 gap-1.5 text-[11px] text-ink-soft">
              {TYPES.map((item) => (
                <span key={item} className="flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full" style={{ backgroundColor: TYPE_COLOR[item] }} />
                  {item}
                </span>
              ))}
            </div>
            <p className="flex items-center gap-1.5 pt-1 text-[11px] text-ink-soft">
              <span className="h-2.5 w-2.5 rounded-full border-[1.5px] border-amber-500" />
              金色外环 = 已收藏
            </p>
          </Card>
        </div>

        <Card className="min-h-[560px] p-0">
          {graph.loading ? (
            <div className="flex h-[560px] items-center justify-center text-sm text-ink-soft">正在构建图谱…</div>
          ) : graph.error ? (
            <div className="p-5">
              <Empty title="图谱加载失败" hint={graph.error} />
            </div>
          ) : nodes.length === 0 ? (
            <div className="p-5">
              <Empty title="当前范围没有记忆" hint="调整空间或类型筛选，或先创建记忆对象" />
            </div>
          ) : view === "graph" ? (
            <div className="relative">
              <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} className="h-[560px] w-full">
                <defs>
                  <radialGradient id="graph-bg" cx="50%" cy="45%" r="70%">
                    <stop offset="0%" stopColor="#f8fafc" />
                    <stop offset="100%" stopColor="#eef2f7" />
                  </radialGradient>
                </defs>
                <rect width={WIDTH} height={HEIGHT} fill="url(#graph-bg)" />
                {edges.map((edge) => {
                  const from = positionById.get(edge.source);
                  const to = positionById.get(edge.target);
                  if (!from || !to) return null;
                  const active = highlighted ? highlighted.has(edge.source) && highlighted.has(edge.target) : false;
                  return (
                    <line
                      key={edge.relation_id}
                      x1={from.x}
                      y1={from.y}
                      x2={to.x}
                      y2={to.y}
                      stroke={active ? "#10b981" : "#cbd5e1"}
                      strokeWidth={active ? 1.8 : 1}
                      opacity={highlighted && !active ? 0.25 : 0.8}
                    />
                  );
                })}
                {nodes.map((node, index) => {
                  const point = positions[index];
                  const radius = 6 + Math.min(node.degree, 8);
                  const dimmed = highlighted ? !highlighted.has(node.id) : false;
                  const focus = node.id === activeId;
                  return (
                    <g
                      key={node.id}
                      transform={`translate(${point.x},${point.y})`}
                      className="cursor-pointer"
                      onMouseEnter={() => setActiveId(node.id)}
                      onMouseLeave={() => setActiveId(null)}
                      onClick={() => router.push(`/memories/${node.id}`)}
                      opacity={dimmed ? 0.28 : 1}
                    >
                      <circle
                        r={radius + (focus ? 4 : 0)}
                        fill={TYPE_COLOR[node.object_type] ?? "#64748b"}
                        fillOpacity={focus ? 0.28 : 0}
                      />
                      {node.pinned ? (
                        <circle r={radius + 4} fill="none" stroke="#f59e0b" strokeWidth={1.4} opacity={0.9} />
                      ) : null}
                      <circle
                        r={radius}
                        fill={TYPE_COLOR[node.object_type] ?? "#64748b"}
                        stroke="#ffffff"
                        strokeWidth={node.status === "ARCHIVED" ? 3 : 1.5}
                        strokeDasharray={node.status === "ARCHIVED" ? "3 2" : undefined}
                      />
                      {nodes.length <= 60 || node.degree >= 3 || focus ? (
                        <text
                          y={radius + 11}
                          textAnchor="middle"
                          className="select-none"
                          fontSize={10}
                          fill="#475569"
                        >
                          {node.title.length > 9 ? `${node.title.slice(0, 9)}…` : node.title}
                        </text>
                      ) : null}
                    </g>
                  );
                })}
              </svg>
              <div className="pointer-events-none absolute bottom-3 left-4 rounded-lg bg-white/85 px-3 py-1.5 text-[10px] text-ink-soft shadow-card">
                {activeNode
                  ? `${activeNode.title} · ${activeNode.object_type} · 度数 ${activeNode.degree}（入 ${activeNode.in_degree} / 出 ${activeNode.out_degree}）`
                  : "悬停查看节点，点击进入详情"}
              </div>
            </div>
          ) : (
            <div className="scroll-thin max-h-[560px] overflow-y-auto p-5">
              {flowGroups.map(([date, items]) => (
                <div key={date} className="mb-5">
                  <p className="mb-2 text-[11px] font-medium uppercase tracking-wide text-ink-faint">{date}</p>
                  <ul className="space-y-2">
                    {items.map((node) => (
                      <li key={node.id} className="relative rounded-lg border border-slate-100 pl-6 pr-3 py-2">
                        <span
                          className="absolute left-2.5 top-3.5 h-2.5 w-2.5 rounded-full"
                          style={{ backgroundColor: TYPE_COLOR[node.object_type] ?? "#64748b" }}
                        />
                        <Link href={`/memories/${node.id}`} className="text-sm text-ink hover:text-primary-strong">
                          {node.pinned ? <span className="mr-1 text-amber-500">★</span> : null}
                          {node.title}
                        </Link>
                        <div className="mt-1 flex flex-wrap items-center gap-2 text-[10px] text-ink-faint">
                          <Badge>{node.object_type}</Badge>
                          <span>{node.space_name ?? "未知空间"}</span>
                          <span>v{node.version_no}</span>
                          {node.degree > 0 ? <span>关联 {node.degree}</span> : <span>孤立</span>}
                          {node.tags.slice(0, 3).map((tag) => (
                            <Badge key={tag}>{tag}</Badge>
                          ))}
                        </div>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}

function Row({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex items-center justify-between">
      <span className="text-ink-soft">{label}</span>
      <span className="font-medium text-ink">{value}</span>
    </div>
  );
}
