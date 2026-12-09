import type {
  Chunk,
  Collection,
  Conversation,
  ConversationDetail,
  DashboardStats,
  DemoInfo,
  DocumentItem,
  Paged,
  Report,
  ReportSummary,
  ResearchRequest,
  Run,
  RunSummary,
  SearchMode,
  SearchResponse,
  SettingsResponse,
  TokenResponse,
  User,
  UserSettings,
} from "./types";

/** API origin. Empty means same-origin (Vite dev proxy / nginx in production). */
export const API_ORIGIN = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");
export const API_BASE = `${API_ORIGIN}/api/v1`;

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  readonly details: unknown;
  readonly retryAfter: number | null;

  constructor(status: number, code: string, message: string, opts: { requestId?: string | null; details?: unknown; retryAfter?: number | null } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = opts.requestId ?? null;
    this.details = opts.details ?? null;
    this.retryAfter = opts.retryAfter ?? null;
  }
}

// ── session plumbing (set by AuthProvider) ──────────────────────────────────────
let authToken: string | null = null;
let unauthorizedHandler: (() => void) | null = null;

export function setAuthToken(token: string | null): void {
  authToken = token;
}
export function getAuthToken(): string | null {
  return authToken;
}
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}
export function notifyUnauthorized(): void {
  unauthorizedHandler?.();
}

const FALLBACK_MESSAGES: Record<number, string> = {
  400: "The request could not be processed.",
  401: "Your session has expired. Please sign in again.",
  403: "You do not have permission to do that.",
  404: "Not found.",
  409: "That conflicts with existing data.",
  413: "The file is too large.",
  415: "That file type is not supported.",
  422: "Some fields are invalid.",
  429: "Too many requests — please slow down.",
  500: "The server hit an unexpected error.",
  503: "A backend service is unavailable.",
};

/** Turn any failed Response into an ApiError using the backend's JSON error envelope. */
export async function errorFromResponse(res: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    /* non-JSON error (e.g. proxy page) */
  }
  const err = (body as { error?: { code?: string; message?: string; request_id?: string; details?: unknown } } | null)?.error;
  const retry = Number(res.headers.get("Retry-After"));
  return new ApiError(res.status, err?.code ?? `http_${res.status}`, err?.message ?? FALLBACK_MESSAGES[res.status] ?? `Request failed (${res.status})`, {
    requestId: err?.request_id ?? res.headers.get("X-Request-ID"),
    details: err?.details,
    retryAfter: Number.isFinite(retry) && retry > 0 ? retry : null,
  });
}

type Query = Record<string, string | number | boolean | null | undefined>;

export function buildUrl(path: string, query?: Query): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  const qs = params.toString();
  return `${API_BASE}${path}${qs ? `?${qs}` : ""}`;
}

interface RequestOptions {
  method?: string;
  body?: unknown;
  query?: Query;
  signal?: AbortSignal;
}

export async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (authToken) headers.Authorization = `Bearer ${authToken}`;
  let body: BodyInit | undefined;
  if (opts.body instanceof FormData) body = opts.body;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  let res: Response;
  try {
    res = await fetch(buildUrl(path, opts.query), { method: opts.method ?? "GET", headers, body, signal: opts.signal });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, "network_error", "Cannot reach the NEXUS API. Check that the backend is running.");
  }
  if (!res.ok) {
    const error = await errorFromResponse(res);
    if (res.status === 401 && authToken) notifyUnauthorized();
    throw error;
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** Multipart upload with progress (fetch cannot report upload progress). */
export function uploadDocument(file: File, collectionId: string | null, onProgress?: (fraction: number) => void, signal?: AbortSignal): Promise<DocumentItem> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", buildUrl("/documents"));
    if (authToken) xhr.setRequestHeader("Authorization", `Bearer ${authToken}`);
    xhr.setRequestHeader("Accept", "application/json");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress?.(e.loaded / e.total);
    };
    xhr.onload = async () => {
      const res = new Response(xhr.responseText || null, {
        status: xhr.status,
        headers: { "Content-Type": "application/json", "Retry-After": xhr.getResponseHeader("Retry-After") ?? "" },
      });
      if (xhr.status >= 200 && xhr.status < 300) resolve((await res.json()) as DocumentItem);
      else {
        if (xhr.status === 401) notifyUnauthorized();
        reject(await errorFromResponse(res));
      }
    };
    xhr.onerror = () => reject(new ApiError(0, "network_error", "Upload failed: the API could not be reached."));
    xhr.onabort = () => reject(new DOMException("Upload cancelled", "AbortError"));
    signal?.addEventListener("abort", () => xhr.abort());
    const form = new FormData();
    form.append("file", file);
    if (collectionId) form.append("collection_id", collectionId);
    xhr.send(form);
  });
}

/** Download an authenticated resource (exports, originals) and hand it to the browser. */
export async function downloadFile(path: string, query: Query | undefined, fallbackName: string): Promise<void> {
  const res = await fetch(buildUrl(path, query), { headers: authToken ? { Authorization: `Bearer ${authToken}` } : {} });
  if (!res.ok) throw await errorFromResponse(res);
  const disposition = res.headers.get("Content-Disposition") ?? "";
  const match = /filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i.exec(disposition);
  const name = match ? decodeURIComponent(match[1] ?? match[2]) : fallbackName;
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// ── endpoints ───────────────────────────────────────────────────────────────────
export const api = {
  auth: {
    login: (email: string, password: string) => request<TokenResponse>("/auth/login", { method: "POST", body: { email, password } }),
    register: (email: string, password: string, full_name: string) =>
      request<TokenResponse>("/auth/register", { method: "POST", body: { email, password, full_name } }),
    me: () => request<User>("/auth/me"),
    demoInfo: () => request<DemoInfo>("/auth/demo"),
    startDemo: () => request<TokenResponse>("/auth/demo", { method: "POST" }),
  },
  collections: {
    list: () => request<Collection[]>("/collections"),
    create: (body: { name: string; description?: string; color?: string }) => request<Collection>("/collections", { method: "POST", body }),
    update: (id: string, body: { name?: string; description?: string; color?: string }) =>
      request<Collection>(`/collections/${id}`, { method: "PATCH", body }),
    remove: (id: string) => request<void>(`/collections/${id}`, { method: "DELETE" }),
  },
  documents: {
    list: (query: { collection_id?: string | null; status?: string | null; q?: string; limit?: number; offset?: number }) =>
      request<Paged<DocumentItem>>("/documents", { query }),
    get: (id: string) => request<DocumentItem>(`/documents/${id}`),
    move: (id: string, collection_id: string | null) => request<DocumentItem>(`/documents/${id}`, { method: "PATCH", body: { collection_id } }),
    remove: (id: string) => request<void>(`/documents/${id}`, { method: "DELETE" }),
    reindex: (id: string) => request<DocumentItem>(`/documents/${id}/reindex`, { method: "POST" }),
    chunks: (id: string, query: { limit?: number; offset?: number; page?: number | null; flagged_only?: boolean }) =>
      request<Paged<Chunk>>(`/documents/${id}/chunks`, { query }),
    download: (id: string, filename: string) => downloadFile(`/documents/${id}/file`, undefined, filename),
  },
  search: (body: { query: string; mode: SearchMode; top_k?: number; collection_id?: string | null; document_ids?: string[]; rerank?: boolean }) =>
    request<SearchResponse>("/search", { method: "POST", body }),
  research: {
    create: (body: ResearchRequest) => request<Run>("/research/runs", { method: "POST", body }),
    list: (query: { limit?: number; offset?: number; status?: string }) => request<RunSummary[]>("/research/runs", { query }),
    get: (id: string) => request<Run>(`/research/runs/${id}`),
    cancel: (id: string) => request<Run>(`/research/runs/${id}/cancel`, { method: "POST" }),
    remove: (id: string) => request<void>(`/research/runs/${id}`, { method: "DELETE" }),
  },
  conversations: {
    list: (query: { q?: string; limit?: number; offset?: number }) => request<Conversation[]>("/conversations", { query }),
    get: (id: string) => request<ConversationDetail>(`/conversations/${id}`),
    rename: (id: string, title: string) => request<Conversation>(`/conversations/${id}`, { method: "PATCH", body: { title } }),
    remove: (id: string) => request<void>(`/conversations/${id}`, { method: "DELETE" }),
  },
  reports: {
    list: (query: { limit?: number; offset?: number }) => request<ReportSummary[]>("/reports", { query }),
    get: (id: string) => request<Report>(`/reports/${id}`),
    create: (run_id: string, title?: string) => request<Report>("/reports", { method: "POST", body: { run_id, title } }),
    remove: (id: string) => request<void>(`/reports/${id}`, { method: "DELETE" }),
    export: (id: string, format: "md" | "pdf", title: string) => downloadFile(`/reports/${id}/export`, { format }, `${title}.${format}`),
  },
  settings: {
    get: () => request<SettingsResponse>("/settings"),
    update: (body: Partial<UserSettings>) => request<SettingsResponse>("/settings", { method: "PUT", body }),
  },
  dashboard: () => request<DashboardStats>("/dashboard"),
};

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 422 && Array.isArray(error.details) && error.details.length) {
      const first = error.details[0] as { loc?: unknown[]; msg?: string };
      const field = first.loc?.filter((p) => p !== "body").join(".");
      return field ? `${error.message}: ${field} — ${first.msg}` : error.message;
    }
    return error.message;
  }
  if (error instanceof Error) return error.message;
  return "Something went wrong.";
}
