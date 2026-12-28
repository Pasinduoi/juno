export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  /** The part of an earlier answer that this message is about. */
  quote?: string;
  /** Attached pictures as data URLs (this session only — stripped from localStorage). */
  images?: string[];
  /** Attached files. The engine keeps their text, on this PC. */
  files?: ChatFile[];
  /** The same in older chats, which had one of each. Read them with picturesOf and filesOf. */
  image?: string;
  file?: ChatFile;
  /** Unix ms from the user's machine when the message was sent/completed. */
  createdAt?: number;
  /** An answer written without the web, so its words are Juno's own and may be remembered on request. */
  plain?: boolean;
  /** What the model thought before answering (this session only — stripped from localStorage). */
  thoughts?: string;
  /** How long it thought, in seconds. */
  thoughtFor?: number;
}

export interface ChatFile {
  id: string;
  name: string;
  /** How many pages, or sheets of a spreadsheet. */
  pages: number;
  /** "part" is a file without pages. PDFs in older chats have none. */
  unit?: "page" | "sheet" | "part";
}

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
