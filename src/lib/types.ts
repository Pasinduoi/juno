export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  /** Base64 data URL of an attached image (display only — stripped from localStorage). */
  image?: string;
  /** An attached PDF. The engine keeps its text, on this PC. */
  file?: ChatFile;
  /** Unix ms from the user's machine when the message was sent/completed. */
  createdAt?: number;
  /** What the model thought before answering (this session only — stripped from localStorage). */
  thoughts?: string;
  /** How long it thought, in seconds. */
  thoughtFor?: number;
}

export interface ChatFile { id: string; name: string; pages: number }

export interface HealthResponse {
  status: "idle" | "loading" | "ready" | "error";
  error: string | null;
  model: string | null;
  engine_loaded: boolean;
  multimodal?: boolean;
  /** The program that runs the model, such as "Strata". */
  engine?: string | null;
  /** Whether dictation and reading aloud are installed. */
  voice?: boolean;
}

export interface Chat {
  id: string;
  title: string;
  messages: Message[];
  createdAt: number;
  favorite?: boolean;
}

export function isTauri(): boolean {
  return typeof window !== "undefined" && (window as any).__TAURI_INTERNALS__ !== undefined;
}
