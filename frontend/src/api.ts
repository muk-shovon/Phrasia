import type {
  AppSettings,
  AuthMe,
  AuthUser,
  DetectorReport,
  DocumentDetail,
  DocumentSummary,
  EditLevel,
  HumanizePayload,
  HumanizeResult,
  JobEvent,
  JobStatus,
  OpsMetrics,
  PlanInfo,
  PlagiarismReport,
  PrivacyInfo,
  Reference,
  SentenceAlternatives,
  SentenceResult,
  SubscriptionInfo,
} from "./types";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(message: string, status: number, code: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

function messageFromPayload(payload: unknown, fallback: string): string {
  if (typeof payload === "string" && payload.trim()) return payload;
  if (!payload || typeof payload !== "object") return fallback;
  const detail = (payload as { detail?: unknown }).detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (detail && typeof detail === "object" && "error" in detail) {
    const error = (detail as { error?: { message?: unknown } }).error;
    if (error && typeof error.message === "string") return error.message;
  }
  return fallback;
}

const TOKEN_KEY = "phrasia_token";

function authToken(): string {
  try { return localStorage.getItem(TOKEN_KEY) ?? ""; } catch { return ""; }
}

/** Seed the API token from ?token=... once, then keep it out of the URL. */
export function captureTokenFromUrl(): void {
  try {
    const url = new URL(window.location.href);
    const token = url.searchParams.get("token");
    if (!token) return;
    localStorage.setItem(TOKEN_KEY, token);
    url.searchParams.delete("token");
    window.history.replaceState({}, "", url.toString());
  } catch { /* ignore */ }
}

function applyAuth(headers: Headers): void {
  const token = authToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  applyAuth(headers);
  // httpOnly session cookies ride along same-origin; the legacy bearer in
  // localStorage is only an operator-token fallback, never the session store.
  const response = await fetch(path, { credentials: "same-origin", ...init, headers });
  if (!response.ok) {
    let payload: unknown = null;
    try { payload = await response.json(); } catch { payload = null; }
    throw new ApiError(messageFromPayload(payload, `Request failed (${response.status}).`), response.status, "request_failed");
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

function json(method: string, body: unknown): RequestInit {
  return { method, body: JSON.stringify(body) };
}

/**
 * Stream one job's server-sent events.
 *
 * ``EventSource`` cannot attach the bearer token, so the stream is read from a
 * normal fetch response. Resolves when the server closes the stream; the caller
 * reconnects with ``lastEventId`` (replay-safe).
 */
export async function streamJob(
  id: string,
  onEvent: (event: JobEvent) => void,
  lastEventId = 0,
  signal?: AbortSignal,
): Promise<void> {
  const headers = new Headers();
  applyAuth(headers);
  if (lastEventId > 0) headers.set("Last-Event-ID", String(lastEventId));
  const response = await fetch(`/api/humanize/jobs/${id}/events`, { headers, signal, credentials: "same-origin" });
  if (!response.ok || !response.body) {
    throw new ApiError(`Could not open the progress stream (${response.status}).`, response.status, "stream_failed");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      boundary = buffer.indexOf("\n\n");
      let eventId = 0;
      let type = "message";
      const dataLines: string[] = [];
      for (const rawLine of block.split("\n")) {
        const line = rawLine.replace(/\r$/, "");
        if (!line || line.startsWith(":")) continue;
        if (line.startsWith("id:")) eventId = Number(line.slice(3).trim()) || 0;
        else if (line.startsWith("event:")) type = line.slice(6).trim();
        else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
      }
      if (!dataLines.length) continue;
      let data: Record<string, unknown> = {};
      try { data = JSON.parse(dataLines.join("\n")) as Record<string, unknown>; }
      catch { data = { message: dataLines.join("\n") }; }
      onEvent({ id: eventId, type, data });
    }
  }
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "Something went wrong.";
}

function slug(title: string): string {
  const base = title.trim().replace(/[^a-zA-Z0-9 -]/g, "").replace(/\s+/g, "-").slice(0, 60);
  return base || "phrasia";
}

export const api = {
  humanize: (payload: HumanizePayload) =>
    request<HumanizeResult>("/api/humanize", json("POST", payload)),

  startJob: (payload: HumanizePayload, idempotencyKey?: string) => {
    const init = json("POST", payload);
    if (idempotencyKey) init.headers = { "Idempotency-Key": idempotencyKey };
    return request<{ job_id: string; status: string }>("/api/humanize/jobs", init);
  },
  job: (id: string) => request<JobStatus>(`/api/humanize/jobs/${id}`),
  levels: () => request<{
    version: number; default: number; levels: EditLevel[]; unshipped: number[];
  }>("/api/levels"),

  authMe: () => request<AuthMe>("/api/auth/me"),
  register: (payload: { email: string; password: string; display_name?: string }) =>
    request<{ access_token: string; user: AuthUser }>("/api/auth/register", json("POST", payload)),
  login: (payload: { email: string; password: string }) =>
    request<{ access_token: string; user: AuthUser }>("/api/auth/login", json("POST", payload)),
  logout: () => request<{ logged_out: boolean }>("/api/auth/logout", json("POST", {})),
  refresh: () => request<{ access_token: string; user: AuthUser }>("/api/auth/refresh", json("POST", {})),

  plans: () => request<{ billing_configured: boolean; plans: PlanInfo[] }>("/api/billing/plans"),
  subscription: () => request<SubscriptionInfo>("/api/billing/subscription"),
  checkout: (plan: string) =>
    request<{ id: string; url: string; plan: string }>("/api/billing/checkout", json("POST", { plan })),
  billingPortal: () =>
    request<{ id: string; url: string }>("/api/billing/portal", json("POST", {})),

  privacy: () => request<PrivacyInfo>("/api/account/privacy"),
  setTrainingConsent: (granted: boolean) =>
    request<{ training_consent: boolean }>("/api/account/training-consent", json("POST", { granted })),
  deleteAccount: (payload: { confirm: boolean; password?: string }) =>
    request<{ deleted: boolean; user_deleted: boolean; counts: Record<string, number> }>(
      "/api/account", { method: "DELETE", body: JSON.stringify(payload), headers: { "Content-Type": "application/json" } },
    ),

  opsMetrics: () => request<OpsMetrics>("/api/ops/metrics"),
  rehumanize: (payload: {
    text: string; tone: string; strength: string; level?: number;
    replace_dashes: boolean; straight_quotes: boolean;
  }) => request<SentenceResult>("/api/humanize/sentence", json("POST", payload)),
  alternatives: (payload: {
    text: string;
    intent: "conservative" | "natural" | "concise";
    tone: string;
    strength: string;
    purpose?: string;
    limit?: number;
  }) => request<SentenceAlternatives>("/api/humanize/alternatives", json("POST", payload)),
  feedback: (payload: {
    action: "accepted" | "rejected" | "edited";
    version_id: number | null;
    sentence_idx: number | null;
    source_text: string;
    final_text: string;
    tone: string;
    strength: string;
    operation?: string;
  }) => request<{ id: number; saved_example: boolean }>("/api/feedback", json("POST", payload)),

  settings: () => request<AppSettings>("/api/settings"),
  aiStatus: () => request<{
    groq: { configured: boolean; working: boolean; state: string; model: string; detail: string };
    ml: { configured: boolean; working: boolean; state: string; model: string; detail: string; metrics?: Record<string, unknown> };
    engine_mode?: string;
  }>("/api/settings/ai-status"),
  saveSettings: (patch: Record<string, unknown>) =>
    request<AppSettings>("/api/settings", { method: "PUT", body: JSON.stringify(patch) }),
  clearCache: () =>
    request<{ deleted: number }>("/api/settings/cache/clear", { method: "POST" }),
  clearHistory: () =>
    request<{ deleted: number }>("/api/settings/clear-history", { method: "POST" }),

  documents: (limit = 100) =>
    request<{ documents: DocumentSummary[] }>(`/api/documents?limit=${limit}`),
  document: (id: number) => request<DocumentDetail>(`/api/documents/${id}`),
  deleteDocument: (id: number) =>
    request<{ deleted: boolean }>(`/api/documents/${id}`, { method: "DELETE" }),

  references: () => request<{ references: Reference[] }>("/api/plagiarism/references"),
  addReference: (title: string, text: string) =>
    request<Reference>("/api/plagiarism/references", json("POST", { title, text })),
  deleteReference: (id: number) =>
    request<{ deleted: boolean }>(`/api/plagiarism/references/${id}`, { method: "DELETE" }),
  checkPlagiarism: (text: string) =>
    request<PlagiarismReport>("/api/plagiarism/check", json("POST", { text })),
  detect: (text: string) =>
    request<DetectorReport>("/api/detector/check", json("POST", { text })),
  score: (text: string) => request<unknown>("/api/score", json("POST", { text })),
  recordCalibration: (payload: {
    detector_name: string; external_percent: number; flagged_sentences: string[];
    proxy_score: number; feature_snapshot?: unknown;
  }) => request<{ id: number; saved: boolean }>("/api/settings/calibration", json("POST", payload)),
  calibrate: () => request<unknown>("/api/settings/calibration/update", { method: "POST" }),

  async download(text: string, title: string, format: "txt" | "docx"): Promise<void> {
    const path = format === "docx" ? "/api/export/docx" : "/api/export";
    const init = json("POST", { text, title });
    const headers = new Headers(init.headers);
    applyAuth(headers);
    const response = await fetch(path, { ...init, headers });
    if (!response.ok) {
      let payload: unknown = null;
      try { payload = await response.json(); } catch { payload = null; }
      throw new ApiError(messageFromPayload(payload, "Could not export this text."), response.status, "export_failed");
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${slug(title)}.${format}`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 2_000);
  },
};
