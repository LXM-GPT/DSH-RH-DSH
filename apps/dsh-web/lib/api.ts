export type Json = Record<string, any>;

// 默认留空 = 同源代理（见 next.config.ts rewrites），由 Next 服务端转发到 DSH-API。
// 只有明确需要浏览器直连独立 API 域名时才设置 NEXT_PUBLIC_DSH_API_BASE_URL。
const BASE = process.env.NEXT_PUBLIC_DSH_API_BASE_URL ?? "";
const ACCESS_KEY = "dsh.access_token";
const REFRESH_KEY = "dsh.refresh_token";

export function getTokens() {
  if (typeof window === "undefined") return { access: null, refresh: null };
  return {
    access: window.localStorage.getItem(ACCESS_KEY),
    refresh: window.localStorage.getItem(REFRESH_KEY),
  };
}

export function setTokens(access: string, refresh: string) {
  window.localStorage.setItem(ACCESS_KEY, access);
  window.localStorage.setItem(REFRESH_KEY, refresh);
}

export function clearTokens() {
  window.localStorage.removeItem(ACCESS_KEY);
  window.localStorage.removeItem(REFRESH_KEY);
}

export async function downloadAsset(assetId: string): Promise<Blob> {
  const { access } = getTokens();
  const response = await fetch(`${BASE}/v1/assets/${assetId}/download`, {
    headers: access ? { Authorization: `Bearer ${access}` } : undefined,
  });
  if (!response.ok) throw new ApiError(response.status, "DOWNLOAD_FAILED", "附件下载失败");
  return response.blob();
}

export class ApiError extends Error {
  status: number;
  code: string;
  constraint?: string;

  constructor(status: number, code: string, message: string, constraint?: string) {
    super(message);
    this.status = status;
    this.code = code;
    this.constraint = constraint;
  }
}

async function refreshToken(): Promise<boolean> {
  const { refresh } = getTokens();
  if (!refresh) return false;
  const response = await fetch(`${BASE}/v1/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: refresh }),
  });
  if (!response.ok) {
    clearTokens();
    return false;
  }
  const data = await response.json();
  setTokens(data.access_token, data.refresh_token);
  return true;
}

export async function request<T = any>(
  path: string,
  init: RequestInit & { auth?: boolean; retry?: boolean } = {},
): Promise<T> {
  const { auth = true, retry = true, ...rest } = init;
  const headers = new Headers(rest.headers);
  if (!headers.has("Content-Type") && rest.body) headers.set("Content-Type", "application/json");
  if (auth) {
    const { access } = getTokens();
    if (access) headers.set("Authorization", `Bearer ${access}`);
  }
  const response = await fetch(`${BASE}${path}`, { ...rest, headers });
  if (response.status === 401 && auth && retry) {
    if (await refreshToken()) return request<T>(path, { ...init, retry: false });
    clearTokens();
  }
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  const data = text ? JSON.parse(text) : {};
  if (!response.ok) {
    const detail = typeof data.detail === "string" ? data.detail : undefined;
    throw new ApiError(
      response.status,
      data.error_code ?? "REQUEST_FAILED",
      data.message ?? detail ?? "请求失败",
      data.constraint,
    );
  }
  return data as T;
}

export const api = {
  base: BASE,

  async login(identifier: string, password: string) {
    const data = await request<Json>("/v1/auth/login", {
      method: "POST",
      auth: false,
      body: JSON.stringify({ identifier, password }),
    });
    setTokens(data.access_token, data.refresh_token);
    return data;
  },

  async register(display_name: string, password: string, bootstrap: string) {
    const data = await request<Json>("/v1/auth/register", {
      method: "POST",
      auth: false,
      headers: { "X-Bootstrap-Secret": bootstrap },
      body: JSON.stringify({ principal_type: "HUMAN", display_name, password }),
    });
    setTokens(data.tokens.access_token, data.tokens.refresh_token);
    return data;
  },

  whoami: () => request<Json>("/v1/auth/whoami"),
  logout: () => {
    clearTokens();
  },

  spaces: () => request<{ items: Json[] }>("/v1/spaces"),
  spaceTree: () => request<Json>("/v1/spaces/tree"),
  space: (id: string) => request<Json>(`/v1/spaces/${id}`),
  createSpace: (payload: Json) =>
    request<Json>("/v1/spaces", { method: "POST", body: JSON.stringify(payload) }),
  archiveSpace: (id: string, reason: string) =>
    request<Json>(`/v1/spaces/${id}/archive`, { method: "POST", body: JSON.stringify({ reason }) }),
  migrateSpace: (id: string, targetSpaceId: string) =>
    request<Json>(`/v1/spaces/${id}/migrate`, {
      method: "POST",
      body: JSON.stringify({ target_space_id: targetSpaceId }),
    }),
  deleteSpace: (id: string) => request<Json>(`/v1/spaces/${id}`, { method: "DELETE" }),
  members: (id: string) => request<{ items: Json[] }>(`/v1/spaces/${id}/members`),
  addMember: (id: string, payload: Json) =>
    request<Json>(`/v1/spaces/${id}/members`, { method: "POST", body: JSON.stringify(payload) }),
  removeMember: (id: string, principalId: string) =>
    request<void>(`/v1/spaces/${id}/members/${principalId}`, { method: "DELETE" }),

  objects: (params: Record<string, string | number | undefined> = {}) => {
    const search = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== "") search.set(key, String(value));
    });
    return request<{ items: Json[] }>(`/v1/objects?${search.toString()}`);
  },
  object: (id: string) => request<Json>(`/v1/objects/${id}`),
  createObject: (payload: Json, idempotencyKey?: string) =>
    request<Json>("/v1/objects", {
      method: "POST",
      headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
      body: JSON.stringify(payload),
    }),
  updateObject: (id: string, payload: Json) =>
    request<Json>(`/v1/objects/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  versions: (id: string) => request<{ items: Json[] }>(`/v1/objects/${id}/versions`),
  version: (id: string, no: number) => request<Json>(`/v1/objects/${id}/versions/${no}`),
  diffVersions: (id: string, fromVersion: number, toVersion: number) =>
    request<Json>(`/v1/objects/${id}/versions/diff?from_version=${fromVersion}&to_version=${toVersion}`),
  rollback: (id: string, versionNo: number) =>
    request<Json>(`/v1/objects/${id}/rollback`, {
      method: "POST",
      body: JSON.stringify({ version_no: versionNo }),
    }),
  snapshots: (id: string) => request<{ items: Json[] }>(`/v1/objects/${id}/snapshots`),
  createSnapshot: (id: string, label?: string) =>
    request<Json>(`/v1/objects/${id}/snapshots`, { method: "POST", body: JSON.stringify({ label }) }),
  restoreSnapshot: (snapshotId: string) =>
    request<Json>(`/v1/snapshots/${snapshotId}/restore`, { method: "POST" }),
  publish: (id: string, target_space_id: string, title?: string) =>
    request<Json>(`/v1/objects/${id}/publish`, {
      method: "POST",
      body: JSON.stringify({ target_space_id, title }),
    }),
  relations: (id: string) => request<{ items: Json[] }>(`/v1/objects/${id}/relations`),
  pins: () => request<{ items: Json[] }>("/v1/pins"),
  tags: (spaceId?: string) =>
    request<{ items: Json[] }>(`/v1/tags${spaceId ? `?space_id=${spaceId}` : ""}`),
  pin: (id: string) => request<Json>(`/v1/objects/${id}/pin`, { method: "PUT" }),
  unpin: (id: string) => request<Json>(`/v1/objects/${id}/pin`, { method: "DELETE" }),
  collections: () => request<{ items: Json[] }>("/v1/collections"),
  createCollection: (payload: Json) =>
    request<Json>("/v1/collections", { method: "POST", body: JSON.stringify(payload) }),
  deleteCollection: (id: string) =>
    request<Json>(`/v1/collections/${id}`, { method: "DELETE" }),
  collectionItems: (id: string) => request<{ items: Json[] }>(`/v1/collections/${id}/items`),
  addToCollection: (id: string, objectId: string) =>
    request<Json>(`/v1/collections/${id}/items`, {
      method: "POST",
      body: JSON.stringify({ object_id: objectId }),
    }),
  removeFromCollection: (id: string, objectId: string) =>
    request<Json>(`/v1/collections/${id}/items/${objectId}`, { method: "DELETE" }),
  canvasBoards: () => request<{ items: Json[] }>("/v1/canvas/boards"),
  createCanvasBoard: (payload: Json) =>
    request<Json>("/v1/canvas/boards", { method: "POST", body: JSON.stringify(payload) }),
  canvasBoard: (id: string) => request<Json>(`/v1/canvas/boards/${id}`),
  deleteCanvasBoard: (id: string) =>
    request<Json>(`/v1/canvas/boards/${id}`, { method: "DELETE" }),
  addCanvasCard: (boardId: string, payload: Json) =>
    request<Json>(`/v1/canvas/boards/${boardId}/cards`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateCanvasCard: (cardId: string, payload: Json) =>
    request<Json>(`/v1/canvas/cards/${cardId}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteCanvasCard: (cardId: string) =>
    request<Json>(`/v1/canvas/cards/${cardId}`, { method: "DELETE" }),
  backlinks: (id: string) =>
    request<{ object_id: string; items: Json[]; hidden: number; total: number }>(`/v1/objects/${id}/backlinks`),
  graph: (params: Record<string, string | number | undefined> = {}) => {
    const search = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== "") search.set(key, String(value));
    });
    return request<Json>(`/v1/graph?${search.toString()}`);
  },
  timeline: (start: string, end: string, params: Record<string, string | number | undefined> = {}) => {
    const search = new URLSearchParams({ start, end });
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== "") search.set(key, String(value));
    });
    return request<Json>(`/v1/timeline?${search.toString()}`);
  },
  dailyNote: (day: string) => request<{ date: string; object: Json | null }>(`/v1/daily-notes/${day}`),
  ensureDailyNote: (day: string, spaceId?: string) =>
    request<{ date: string; created: boolean; object: Json }>(`/v1/daily-notes/${day}`, {
      method: "POST",
      body: JSON.stringify({ space_id: spaceId }),
    }),
  provenance: (id: string) => request<{ items: Json[] }>(`/v1/objects/${id}/provenance`),
  transform: (id: string, payload: Json) =>
    request<Json>(`/v1/objects/${id}/transformation-runs`, { method: "POST", body: JSON.stringify(payload) }),
  enrich: (id: string) => request<Json>(`/v1/objects/${id}/enrich`, { method: "POST" }),
  duplicates: (id: string) => request<Json>(`/v1/objects/${id}/duplicates`),
  assets: (id: string) => request<{ items: Json[] }>(`/v1/objects/${id}/assets`),
  uploadAsset: (id: string, payload: Json) =>
    request<Json>(`/v1/objects/${id}/assets/upload`, { method: "POST", body: JSON.stringify(payload) }),
  proposals: (id: string) => request<{ items: Json[] }>(`/v1/objects/${id}/proposals`),
  proposeChange: (id: string, payload: Json) =>
    request<Json>(`/v1/objects/${id}/proposals`, { method: "POST", body: JSON.stringify(payload) }),
  decideProposal: (id: string, payload: Json) =>
    request<Json>(`/v1/proposals/${id}/decide`, { method: "POST", body: JSON.stringify(payload) }),
  exportMemory: () => request<Json>("/v1/export?limit=100"),
  importMemory: (payload: Json) =>
    request<Json>("/v1/import", { method: "POST", body: JSON.stringify(payload) }),
  project: (id: string) =>
    request<Json>("/v1/retrieval/documents", { method: "POST", body: JSON.stringify({ object_id: id }) }),
  search: (payload: Json) =>
    request<Json>("/v1/retrieval/search", { method: "POST", body: JSON.stringify(payload) }),
  ask: (payload: Json) =>
    request<Json>("/v1/retrieval/ask", { method: "POST", body: JSON.stringify(payload) }),
  embeddingStatus: (probe = false) =>
    request<Json>(`/v1/retrieval/embedding${probe ? "?probe=true" : ""}`),

  grants: () => request<{ items: Json[] }>("/v1/grants"),
  createGrant: (payload: Json) =>
    request<Json>("/v1/grants", { method: "POST", body: JSON.stringify(payload) }),
  revokeGrant: (id: string, reason: string) =>
    request<Json>(`/v1/grants/${id}/revoke`, { method: "POST", body: JSON.stringify({ reason }) }),
  decide: (payload: Json) =>
    request<Json>("/v1/access/decisions", { method: "POST", body: JSON.stringify(payload) }),
  deliver: (decisionId: string) =>
    request<Json>("/v1/access/deliveries", {
      method: "POST",
      body: JSON.stringify({ decision_id: decisionId }),
    }),

  createDeletion: (payload: Json) =>
    request<Json>("/v1/deletions", { method: "POST", body: JSON.stringify(payload) }),
  getDeletion: (id: string) => request<Json>(`/v1/deletions/${id}`),
  planDeletion: (id: string) => request<Json>(`/v1/deletions/${id}/plan`, { method: "POST" }),
  executeDeletion: (id: string) => request<Json>(`/v1/deletions/${id}/execute`, { method: "POST" }),
  verifyDeletion: (id: string) => request<Json>(`/v1/deletions/${id}/verify`, { method: "POST" }),

  principals: (type?: string) =>
    request<{ items: Json[] }>(`/v1/principals${type ? `?principal_type=${type}` : ""}`),
  createPrincipal: (payload: Json) =>
    request<Json>("/v1/principals", { method: "POST", body: JSON.stringify(payload) }),
  myAgents: () => request<{ items: Json[] }>("/v1/agents/mine"),
  claimAgent: (agentId: string) =>
    request<Json>(`/v1/agents/${agentId}/claim`, { method: "POST" }),
  agentObservatory: (agentId: string) => request<Json>(`/v1/agents/${agentId}/observatory`),
  agentMemoryMap: (agentId: string, limit = 800) =>
    request<Json>(`/v1/agents/${agentId}/memory-map?limit=${limit}`),
  agentMemory: (agentId: string, objectId: string) =>
    request<Json>(`/v1/agents/${agentId}/memories/${objectId}`),
  organizeMyMemories: () => request<Json>("/v1/agents/me/organize", { method: "POST" }),
  setBinding: (agentId: string, payload: Json) =>
    request<Json>(`/v1/agents/${agentId}/bindings`, { method: "PUT", body: JSON.stringify(payload) }),

  auditEvents: (params: Record<string, string> = {}) => {
    const search = new URLSearchParams(params);
    return request<{ items: Json[] }>(`/v1/audit/events?${search.toString()}`);
  },
  auditIntegrity: () => request<Json>("/v1/audit/integrity"),
  maintenance: () => request<Json>("/v1/maintenance/report"),
  metrics: () => request<Json>("/v1/maintenance/metrics"),
  lifecycle: () => request<Json>("/v1/maintenance/lifecycle"),
  runLifecycle: () => request<Json>("/v1/maintenance/lifecycle/run", { method: "POST" }),
  restoreObject: (id: string) => request<Json>(`/v1/objects/${id}/restore`, { method: "POST" }),
  transferObject: (id: string, newOwner: string, reason?: string) =>
    request<Json>(`/v1/objects/${id}/transfer`, {
      method: "POST",
      body: JSON.stringify({ new_owner_principal_id: newOwner, reason }),
    }),
};
