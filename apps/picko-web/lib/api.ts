export type Json = Record<string, any>;

const BASE = process.env.NEXT_PUBLIC_PICKO_API_BASE_URL ?? "http://localhost:8002";
const ACCESS_KEY = "picko.access_token";
const REFRESH_KEY = "picko.refresh_token";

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

export class ApiError extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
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
  const text = await response.text();
  const data = text ? JSON.parse(text) : {};
  if (!response.ok) {
    throw new ApiError(
      response.status,
      data.error_code ?? "REQUEST_FAILED",
      data.message ?? (typeof data.detail === "string" ? data.detail : "请求失败"),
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
    setTokens(data.tokens.access_token, data.tokens.refresh_token);
    return data;
  },

  async register(email: string, display_name: string, password: string, bootstrap: string) {
    const data = await request<Json>("/v1/auth/register", {
      method: "POST",
      auth: false,
      headers: { "X-Bootstrap-Secret": bootstrap },
      body: JSON.stringify({ email, display_name, password }),
    });
    setTokens(data.tokens.access_token, data.tokens.refresh_token);
    return data;
  },

  whoami: () => request<Json>("/v1/auth/whoami"),
  logout: () => clearTokens(),

  providers: () => request<{ items: Json[] }>("/v1/providers"),
  createProvider: (payload: Json) =>
    request<Json>("/v1/providers", { method: "POST", body: JSON.stringify(payload) }),
  verifyProvider: (id: string) => request<Json>(`/v1/providers/${id}/verify`, { method: "POST" }),
  probeProvider: (id: string) => request<Json>(`/v1/providers/${id}/probe`, { method: "POST" }),
  updateProvider: (id: string, payload: Json) =>
    request<Json>(`/v1/providers/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  invokeProvider: (id: string, payload: Json) =>
    request<Json>(`/v1/providers/${id}/invoke`, { method: "POST", body: JSON.stringify(payload) }),
  providerUsage: (id: string) => request<Json>(`/v1/providers/${id}/usage`),
  routeChat: (payload: Json) =>
    request<Json>("/v1/inference/chat", { method: "POST", body: JSON.stringify(payload) }),

  agents: () => request<{ items: Json[] }>("/v1/agents"),
  createAgent: (payload: Json) => request<Json>("/v1/agents", { method: "POST", body: JSON.stringify(payload) }),
  updateAgent: (id: string, payload: Json) =>
    request<Json>(`/v1/agents/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  addEndpoint: (id: string, payload: Json) =>
    request<Json>(`/v1/agents/${id}/endpoints`, { method: "POST", body: JSON.stringify(payload) }),

  tools: () => request<{ items: Json[] }>("/v1/tools"),
  createTool: (payload: Json) => request<Json>("/v1/tools", { method: "POST", body: JSON.stringify(payload) }),
  grantTool: (id: string, payload: Json) =>
    request<Json>(`/v1/tools/${id}/grants`, { method: "POST", body: JSON.stringify(payload) }),
  revokeTool: (id: string, agentId: string) =>
    request<Json>(`/v1/tools/${id}/revoke`, {
      method: "POST",
      body: JSON.stringify({ agent_id: agentId }),
    }),
  invokeTool: (id: string, payload: Json) =>
    request<Json>(`/v1/tools/${id}/invoke`, { method: "POST", body: JSON.stringify(payload) }),
  toolInvocations: (id: string) => request<{ items: Json[] }>(`/v1/tools/${id}/invocations`),

  projects: () => request<{ items: Json[] }>("/v1/projects"),
  project: (id: string) => request<Json>(`/v1/projects/${id}`),
  createProject: (payload: Json) =>
    request<Json>("/v1/projects", { method: "POST", body: JSON.stringify(payload) }),
  updateProjectStatus: (id: string, payload: Json) =>
    request<Json>(`/v1/projects/${id}/status`, { method: "PATCH", body: JSON.stringify(payload) }),
  members: (id: string) => request<{ items: Json[] }>(`/v1/projects/${id}/members`),
  addMember: (id: string, payload: Json) =>
    request<Json>(`/v1/projects/${id}/members`, { method: "POST", body: JSON.stringify(payload) }),

  tasks: (projectId: string, status?: string) =>
    request<{ items: Json[] }>(`/v1/projects/${projectId}/tasks${status ? `?status=${status}` : ""}`),
  createTask: (projectId: string, payload: Json) =>
    request<Json>(`/v1/projects/${projectId}/tasks`, { method: "POST", body: JSON.stringify(payload) }),
  updateTask: (taskId: string, payload: Json) =>
    request<Json>(`/v1/tasks/${taskId}`, { method: "PATCH", body: JSON.stringify(payload) }),
  decomposeTask: (taskId: string, items: Json[]) =>
    request<Json>(`/v1/tasks/${taskId}/decompose`, { method: "POST", body: JSON.stringify({ items }) }),
  plan: (projectId: string) =>
    request<Json>(`/v1/projects/${projectId}/orchestration/plan`, { method: "POST" }),
  dispatch: (projectId: string) =>
    request<Json>(`/v1/projects/${projectId}/orchestration/dispatch`, { method: "POST" }),
  runOrchestration: (projectId: string, maxRounds = 5) =>
    request<Json>(`/v1/projects/${projectId}/orchestration/run?max_rounds=${maxRounds}`, { method: "POST" }),

  decisions: (projectId: string) => request<{ items: Json[] }>(`/v1/projects/${projectId}/decisions`),
  createDecision: (projectId: string, payload: Json) =>
    request<Json>(`/v1/projects/${projectId}/decisions`, { method: "POST", body: JSON.stringify(payload) }),
  resolveDecision: (decisionId: string, payload: Json) =>
    request<Json>(`/v1/decisions/${decisionId}/resolve`, { method: "POST", body: JSON.stringify(payload) }),
  approvals: (projectId: string) => request<{ items: Json[] }>(`/v1/projects/${projectId}/approvals`),
  resolveApproval: (approvalId: string, payload: Json) =>
    request<Json>(`/v1/approvals/${approvalId}/resolve`, { method: "POST", body: JSON.stringify(payload) }),

  workspaces: (projectId: string) => request<{ items: Json[] }>(`/v1/projects/${projectId}/workspaces`),
  createWorkspace: (projectId: string, payload: Json) =>
    request<Json>(`/v1/projects/${projectId}/workspaces`, { method: "POST", body: JSON.stringify(payload) }),
  files: (workspaceId: string) => request<{ items: Json[] }>(`/v1/workspaces/${workspaceId}/files`),
  registerFile: (workspaceId: string, payload: Json) =>
    request<Json>(`/v1/workspaces/${workspaceId}/files`, { method: "POST", body: JSON.stringify(payload) }),

  artifacts: (projectId: string) => request<{ items: Json[] }>(`/v1/projects/${projectId}/artifacts`),
  createArtifact: (projectId: string, payload: Json) =>
    request<Json>(`/v1/projects/${projectId}/artifacts`, { method: "POST", body: JSON.stringify(payload) }),
  reviewArtifact: (artifactId: string, payload: Json) =>
    request<Json>(`/v1/artifacts/${artifactId}/reviews`, { method: "POST", body: JSON.stringify(payload) }),

  monitor: (projectId: string) => request<Json>(`/v1/projects/${projectId}/monitor`),
  dshLink: (agentId: string, payload: Json) =>
    request<Json>(`/v1/agents/${agentId}/dsh-link`, { method: "POST", body: JSON.stringify(payload) }),
  pushMemory: (projectId: string, payload: Json) =>
    request<Json>(`/v1/projects/${projectId}/memory/push`, { method: "POST", body: JSON.stringify(payload) }),
};
