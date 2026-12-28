import { API, apiFetch } from "./api";
import { stampMessage } from "./time";
import { filesOf, picturesOf } from "./attach";
import { isTauri, type ChatFile, type Message } from "./types";

export async function fetchHealth() {
  const res = await fetch(`${API}/health`);
  return res.json();
}

export async function reloadModel(modelPath: string) {
  const res = await apiFetch("/reload", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ model_path: modelPath }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Could not load the model");
  return data;
}

export async function cancelGeneration() {
  await apiFetch("/chat/cancel", { method: "POST" });
}

export interface FsEntry {
  name: string;
  path: string;
  is_dir: boolean;
  size?: number | null;
}

export interface FsListing {
  path: string;
  parent: string | null;
  home: string;
  separator: string;
  entries: FsEntry[];
}

/** Browse the local filesystem via the sidecar (returns absolute paths). */
export async function listDirectory(path?: string): Promise<FsListing> {
  const res = await apiFetch(`/fs/list${path ? `?path=${encodeURIComponent(path)}` : ""}`);
  if (!res.ok) {
    const error = await res.json().catch(() => ({}));
    throw new Error(error.detail || "Could not open folder");
  }
  return res.json();
}

/** Hands a file to the engine, which reads its text and keeps that on this PC. */
export async function addFile(file: File): Promise<ChatFile> {
  const res = await apiFetch(`/chat/files?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Couldn't read this file. Try again.");
  return data;
}

export interface ChatOptions {
  system?: string;
  temperature?: number;
  maxTokens?: number;
  internetEnabled?: boolean;
  /** Let the model think before it answers: slower, but better at hard questions. */
  think?: boolean;
}

export async function streamChat(
  messages: Message[],
  onToken: (token: string) => void,
  signal?: AbortSignal,
  options: ChatOptions = {},
  onSearching?: (query: string) => void,
  onThinking?: (text: string) => void,
  /** Something was remembered or forgotten. */
  onMemory?: () => void,
) {
  // Pictures go along with every question, so that the model still sees the earlier ones.
  const apiMessages = messages.map((m) => {
    if (m.role !== "user") return { role: m.role, content: m.content, ...(m.plain && { plain: true }) };
    const text = stampMessage(m.content, m.createdAt);
    const files = filesOf(m).map((f) => f.id);
    const pictures = picturesOf(m).map((url) => ({ type: "image_url", image_url: { url } }));
    return { role: m.role, files, ...(m.quote && { quote: m.quote }), content: pictures.length ? [...pictures, { type: "text", text }] : text };
  });
  const body: Record<string, unknown> = { messages: apiMessages };
  if (options.system) body.system = options.system;
  if (typeof options.temperature === "number") body.temperature = options.temperature;
  if (typeof options.maxTokens === "number") body.max_tokens = options.maxTokens;
  if (options.internetEnabled) body.internet_enabled = true;
  if (options.think) body.think = true;

  const res = await apiFetch("/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });

  if (!res.ok) {
    const error = await res.json();
    throw new Error(error.detail || "Request failed");
  }

  const reader = res.body?.getReader();
  // stream: true preserves multi-byte UTF-8 characters split across chunk boundaries.
  const decoder = new TextDecoder("utf-8", { fatal: false });

  if (!reader) return;

  let buf = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buf += decoder.decode(value, { stream: true });
    const lines = buf.split("\n");
    buf = lines.pop() ?? "";

    for (const line of lines) {
      if (line.startsWith("data: ")) {
        const data = line.slice(6).trim();
        if (data === "[DONE]") return;
        try {
          const parsed = JSON.parse(data);
          if (parsed.searching !== undefined) {
            onSearching?.(parsed.searching);
          } else if (parsed.memory) {
            onMemory?.();
          } else if (parsed.thinking !== undefined) {
            onThinking?.(parsed.thinking);
          } else if (parsed.token !== undefined) {
            onToken(parsed.token);
          }
        } catch (e) {
          // Ignore parse errors
        }
      }
    }
  }
}

export async function getSavedModelPath(): Promise<string> {
  return localStorage.getItem("modelPath") ?? "";
}

export async function pickModelFile(): Promise<string | null> {
  if (!isTauri()) return null;
  // Loaded dynamically so the plain-browser build never pulls in Tauri-only code.
  const { open } = await import("@tauri-apps/plugin-dialog");
  const selected = await open({
    multiple: false,
    directory: false,
    title: "Select a GGUF model file",
    filters: [{ name: "GGUF Model", extensions: ["gguf"] }],
  });
  return typeof selected === "string" ? selected : null;
}

export async function pickFolder(): Promise<string | null> {
  if (!isTauri()) return null;
  const { open } = await import("@tauri-apps/plugin-dialog");
  const selected = await open({ multiple: false, directory: true, title: "Choose a folder for the agent" });
  return typeof selected === "string" ? selected : null;
}
