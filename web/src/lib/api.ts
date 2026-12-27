import type { Me } from "./types";

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}
interface Grant { access_token: string; expires_in: number; user: Me }

// The access token lives in memory only; the refresh token is an HttpOnly cookie scripts cannot read.
let token: string | null = null;
let expiresAt = 0;
let refreshing: Promise<Me | null> | null = null;
let onSignedOut = () => {};
export const setSignedOutHandler = (fn: () => void) => { onSignedOut = fn; };

function accept(g: Grant): Me { token = g.access_token; expiresAt = Date.now() + g.expires_in * 1000; return g.user; }

async function failure(r: Response): Promise<ApiError> {
  const body = await r.json().catch(() => null);
  return new ApiError(typeof body?.detail === "string" ? body.detail : `The request failed (${r.status})`, r.status);
}
async function send(path: string, init: RequestInit): Promise<Response> {
  try { return await fetch(path, init); } catch { throw new ApiError("The server cannot be reached. Check your connection", 0); }
}
export function refresh(): Promise<Me | null> {
  refreshing ??= (async () => {
    const r = await send("/api/auth/refresh", { method: "POST" });
    if (r.status === 401) { token = null; return null; }
    if (!r.ok) throw await failure(r);
    return accept(await r.json());
  })().finally(() => { refreshing = null; });
  return refreshing;
}
export async function freshToken(): Promise<string | null> {
  if (!token || Date.now() > expiresAt - 60_000) { if (!(await refresh())) { onSignedOut(); return null; } }
  return token;
}
async function request(method: string, path: string, body?: unknown): Promise<Response> {
  const t = await freshToken();
  if (!t) throw new ApiError("Sign in to continue", 401);
  const headers: Record<string, string> = { Authorization: `Bearer ${t}` };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const r = await send(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (r.status === 401) { token = null; onSignedOut(); }
  if (!r.ok) throw await failure(r);
  return r;
}
const json = async <T>(p: Promise<Response>): Promise<T> => { const r = await p; return (r.status === 204 ? undefined : await r.json()) as T; };
export const api = {
  get: <T>(path: string) => json<T>(request("GET", path)),
  post: <T>(path: string, body?: unknown) => json<T>(request("POST", path, body)),
  put: <T>(path: string, body: unknown) => json<T>(request("PUT", path, body)),
  patch: <T>(path: string, body: unknown) => json<T>(request("PATCH", path, body)),
  del: (path: string) => json<void>(request("DELETE", path)),
  async download(path: string) {
    const r = await request("GET", path);
    const name = /filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") ?? "")?.[1] ?? "download";
    const url = URL.createObjectURL(await r.blob());
    Object.assign(document.createElement("a"), { href: url, download: name }).click();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  },
};
export async function signIn(path: "login" | "register", body: unknown): Promise<Me> {
  const r = await send(`/api/auth/${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) throw await failure(r);
  return accept(await r.json());
}
export async function changePassword(current: string, next: string) { accept(await api.post<Grant>("/api/auth/password", { current, new: next })); }
export async function signOut() { await send("/api/auth/logout", { method: "POST" }).catch(() => {}); token = null; }
export function query(params: Record<string, string | number | undefined | null>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  return q.size ? `?${q}` : "";
}
