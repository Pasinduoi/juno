import { isTauri } from "./types";

export const API = "http://localhost:8765";

let token: Promise<string> | null = null;

/** The secret that proves a request comes from this window and not from a website. */
function getToken(): Promise<string> {
  token ??= (async () => {
    if (isTauri()) {
      const { invoke } = await import("@tauri-apps/api/core");
      return invoke<string>("sidecar_token");
    }
    const res = await fetch("/__juno-token");
    if (!res.ok) throw new Error("Juno's engine isn't running");
    return res.text();
  })();
  token.catch(() => { token = null; });
  return token;
}

export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const send = async () =>
    fetch(`${API}${path}`, { ...init, headers: { ...init.headers, "X-Juno-Token": await getToken() } });
  const res = await send();
  if (res.status !== 401) return res;
  token = null; // the engine restarted with a new token
  return send();
}

/** Sends and reads JSON, and turns failures into readable errors. */
export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const res = await apiFetch(path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Something went wrong. Try again.");
  return data as T;
}
