/** Typed client for the Security Watch API. Tokens live in memory; the refresh token in sessionStorage. */

export type Role = "admin" | "operator";
export type IncidentStatus = "open" | "acknowledged" | "resolved" | "false_alarm";

export interface User {
  id: number;
  email: string;
  full_name: string;
  role: Role;
  is_active: boolean;
  created_at: string;
}

export interface Incident {
  id: number;
  camera_id: number | null;
  camera_name: string;
  type: string;
  status: IncidentStatus;
  detected_at: string;
  has_snapshot: boolean;
  has_clip: boolean;
  details: string;
  person_id: number | null;
  person_name: string | null;
  /** True when no enrolled person was matched. */
  person_unknown: boolean;
  acknowledged_by_id: number | null;
  acknowledged_at: string | null;
  resolved_at: string | null;
  notes: string;
}

export interface IncidentPage {
  items: Incident[];
  total: number;
}

export interface Notification {
  id: number;
  kind: string;
  status: string;
  recipients: number;
  error: string;
  created_at: string;
}

/** "shop": shoplifting. "home": unknown person leaving with things. */
export type CameraMode = "shop" | "home";

export interface Camera {
  mode: CameraMode;
  id: number;
  name: string;
  location: string;
  enabled: boolean;
  sensitivity: number;
  fall_hold_seconds: number;
  /** Door area as "x1,y1,x2,y2" fractions of the frame, or null. */
  exit_zone: string | null;
  /** Checkout/payment area, same format. Someone who stood here counts as having paid. */
  checkout_zone: string | null;
  source_hint: string;
  created_at: string;
}

export interface CameraInput {
  mode: CameraMode;
  name: string;
  location: string;
  enabled: boolean;
  sensitivity: number;
  fall_hold_seconds: number;
  exit_zone?: string | null;
  checkout_zone?: string | null;
  source?: string;
}

export interface CameraTestResult {
  ok: boolean;
  message: string;
  width: number | null;
  height: number | null;
}

export type VideoJobStatus = "queued" | "running" | "done" | "failed";

export interface VideoJob {
  id: number;
  filename: string;
  status: VideoJobStatus;
  progress: number;
  error: string;
  camera_id: number | null;
  mode: CameraMode;
  created_at: string;
  /** Seconds to receive, save and check the upload (null for older uploads). */
  upload_seconds: number | null;
  /** When analysis began (null while queued, and for older uploads). */
  started_at: string | null;
  finished_at: string | null;
  /** Falls or thefts the analysis found in the video. */
  incident_ids: number[];
}

export interface Person {
  id: number;
  name: string;
  notes: string;
  consent: boolean;
  consent_at: string | null;
  sample_count: number;
  created_at: string;
}

export interface EnrollResult {
  accepted: number;
  rejected: { filename: string; reason: string }[];
  sample_count: number;
}

export interface AppSettings {
  alert_recipients: string[];
  retention_days: number;
  face_match_threshold: number;
  escalation_minutes: number;
}

interface TokenPair {
  access_token: string;
  refresh_token: string;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

const REFRESH_KEY = "fg.refresh";
let accessToken: string | null = null;
let onSignedOut: () => void = () => {};
let refreshing: Promise<boolean> | null = null;

function readRefresh(): string | null {
  try {
    return sessionStorage.getItem(REFRESH_KEY);
  } catch {
    return null;
  }
}

function storeTokens(pair: TokenPair | null) {
  accessToken = pair?.access_token ?? null;
  try {
    if (pair) sessionStorage.setItem(REFRESH_KEY, pair.refresh_token);
    else sessionStorage.removeItem(REFRESH_KEY);
  } catch {
    /* storage unavailable: the session just will not survive a reload */
  }
}

export function setSignedOutHandler(handler: () => void) {
  onSignedOut = handler;
}

export function hasStoredSession(): boolean {
  return readRefresh() !== null;
}

/** Exchange the refresh token for a new pair. Concurrent callers share one request. */
function refreshSession(): Promise<boolean> {
  refreshing ??= (async () => {
    const token = readRefresh();
    if (!token) return false;
    try {
      const res = await fetch("/api/v1/auth/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: token }),
      });
      if (!res.ok) return false;
      storeTokens((await res.json()) as TokenPair);
      return true;
    } catch {
      return false;
    }
  })().finally(() => {
    refreshing = null;
  });
  return refreshing;
}

/** A just-issued access token for the WebSocket handshake (the old one may have expired). */
export async function freshAccessToken(): Promise<string | null> {
  return (await refreshSession()) ? accessToken : null;
}

async function errorMessage(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail) && body.detail[0]?.msg) return body.detail[0].msg;
  } catch {
    /* not JSON */
  }
  return `Request failed (${res.status})`;
}

interface RequestOptions {
  method?: string;
  json?: unknown;
  form?: FormData;
  auth?: boolean;
}

async function send(path: string, opts: RequestOptions, retry: boolean): Promise<Response> {
  const headers: Record<string, string> = {};
  if (opts.json !== undefined) headers["Content-Type"] = "application/json";
  if (opts.auth !== false && accessToken) headers.Authorization = `Bearer ${accessToken}`;
  const res = await fetch(`/api/v1${path}`, {
    method: opts.method ?? "GET",
    headers,
    body: opts.form ?? (opts.json !== undefined ? JSON.stringify(opts.json) : undefined),
  });
  if (res.status === 401 && opts.auth !== false && retry) {
    if (await refreshSession()) return send(path, opts, false);
    storeTokens(null);
    onSignedOut();
  }
  return res;
}

async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const res = await send(path, opts, true);
  if (!res.ok) throw new ApiError(res.status, await errorMessage(res));
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export async function login(email: string, password: string): Promise<User> {
  const pair = await request<TokenPair>("/auth/login", {
    method: "POST",
    json: { email, password },
    auth: false,
  });
  storeTokens(pair);
  return request<User>("/auth/me");
}

export async function restoreSession(): Promise<User | null> {
  if (!(await refreshSession())) return null;
  return request<User>("/auth/me");
}

export function logout() {
  storeTokens(null);
}

export const api = {
  changePassword: (current_password: string, new_password: string) =>
    request<void>("/auth/change-password", {
      method: "POST",
      json: { current_password, new_password },
    }),

  incidents: (params: { status?: IncidentStatus; limit?: number; offset?: number } = {}) => {
    const query = new URLSearchParams();
    if (params.status) query.set("status", params.status);
    query.set("limit", String(params.limit ?? 25));
    query.set("offset", String(params.offset ?? 0));
    return request<IncidentPage>(`/incidents?${query}`);
  },
  incident: (id: number) => request<Incident>(`/incidents/${id}`),
  notifications: (id: number) => request<Notification[]>(`/incidents/${id}/notifications`),
  act: (id: number, action: "acknowledge" | "resolve" | "false-alarm", notes = "") =>
    request<Incident>(`/incidents/${id}/${action}`, { method: "POST", json: { notes } }),
  async snapshot(id: number): Promise<Blob> {
    const res = await send(`/incidents/${id}/snapshot`, {}, true);
    if (!res.ok) throw new ApiError(res.status, await errorMessage(res));
    return res.blob();
  },

  async clip(id: number): Promise<Blob> {
    const res = await send(`/incidents/${id}/clip`, {}, true);
    if (!res.ok) throw new ApiError(res.status, await errorMessage(res));
    return res.blob();
  },

  videoJobs: () => request<VideoJob[]>("/video-jobs"),
  uploadVideo(file: File, mode: CameraMode) {
    const form = new FormData();
    form.append("file", file, file.name);
    form.append("mode", mode);
    return request<VideoJob>("/video-jobs", { method: "POST", form });
  },
  deleteVideoJob: (id: number) => request<void>(`/video-jobs/${id}`, { method: "DELETE" }),

  cameras: () => request<Camera[]>("/cameras"),
  createCamera: (body: CameraInput) => request<Camera>("/cameras", { method: "POST", json: body }),
  updateCamera: (id: number, body: Partial<CameraInput>) =>
    request<Camera>(`/cameras/${id}`, { method: "PATCH", json: body }),
  deleteCamera: (id: number) => request<void>(`/cameras/${id}`, { method: "DELETE" }),
  /** Newest live frame with face name tags, or null when the worker is not sending video. */
  async liveFrame(id: number): Promise<Blob | null> {
    const res = await send(`/cameras/${id}/frame`, {}, true);
    if (res.status === 204) return null;
    if (!res.ok) throw new ApiError(res.status, await errorMessage(res));
    return res.blob();
  },
  testCamera: (id: number) => request<CameraTestResult>(`/cameras/${id}/test`, { method: "POST" }),

  people: () => request<Person[]>("/people"),
  createPerson: (body: { name: string; notes: string; consent: boolean }) =>
    request<Person>("/people", { method: "POST", json: body }),
  updatePerson: (id: number, body: Partial<{ name: string; notes: string; consent: boolean }>) =>
    request<Person>(`/people/${id}`, { method: "PATCH", json: body }),
  deletePerson: (id: number) => request<void>(`/people/${id}`, { method: "DELETE" }),
  enrollFaces(id: number, photos: Blob[]) {
    const form = new FormData();
    photos.forEach((photo, i) => form.append("photos", photo, `capture-${i + 1}.jpg`));
    return request<EnrollResult>(`/people/${id}/faces`, { method: "POST", form });
  },
  clearFaces: (id: number) => request<void>(`/people/${id}/faces`, { method: "DELETE" }),

  users: () => request<User[]>("/users"),
  createUser: (body: { email: string; full_name: string; password: string; role: Role }) =>
    request<User>("/users", { method: "POST", json: body }),
  updateUser: (
    id: number,
    body: Partial<{ full_name: string; role: Role; is_active: boolean; password: string }>,
  ) => request<User>(`/users/${id}`, { method: "PATCH", json: body }),

  settings: () => request<AppSettings>("/settings"),
  saveSettings: (body: Partial<AppSettings>) =>
    request<AppSettings>("/settings", { method: "PUT", json: body }),
  testEmail: () => request<{ sent_to: number }>("/settings/test-email", { method: "POST" }),
};
