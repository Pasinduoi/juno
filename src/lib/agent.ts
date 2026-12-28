import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";

export type Level = "ask" | "folder" | "full";
export type RunStatus = "queued" | "running" | "waiting" | "done" | "failed" | "stopped" | "interrupted";

export interface Approval { id: string; tool: string; target: string; reason: string; detail: string; cut: boolean; at: number }

export interface Step {
  id: string;
  kind: "text" | "tool" | "user" | "note";
  at: number;
  text?: string;
  /** What a reply of the user is about. */
  quote?: string;
  tool?: string;
  target?: string;
  output?: string;
  status?: "running" | "done" | "failed" | "blocked";
}

/** A file or folder dropped on a task. */
export interface TaskItem { name: string; folder: boolean; path: string }

export interface RunSummary {
  id: string; task: string; folders: string[]; level: Level; status: RunStatus;
  created: number; started: number | null; finished: number | null;
  approvals: Approval[]; result: string; error: string; schedule: string; seen: boolean; last: string;
}

export interface Run extends Omit<RunSummary, "last"> {
  steps: Step[];
  changed: Change[];
  /** Paths of what was dropped on it. */
  files?: string[];
}

/** One file change of a task, see sidecar/undo.py. */
export interface Change {
  path: string;
  /** A copy from before the task, or "" for a new file. */
  original?: string;
  moved_from?: string;
  trashed?: number;
  undone?: boolean;
  /** Why it couldn't be undone. */
  left?: string;
}

/** A deleted task whose files can still be put back. */
export interface Kept { id: string; task: string; deleted: number; files: number; left: number }

export type Repeat = "once" | "hours" | "daily" | "weekdays" | "weekly";

export interface Schedule {
  id?: string; task: string; folders: string[]; level: Level; repeat: Repeat; enabled: boolean;
  at?: number; every?: number; time?: string; day?: number; next?: number | null; last_run?: string; files?: string[];
}

export interface Reminder { id: string; text: string; at: number; rang: boolean }

export interface AgentState {
  rev: number; installed: boolean; usable: boolean;
  settings: { folders: string[]; level: Level };
  schedules: Schedule[]; runs: RunSummary[]; reminders: Reminder[];
  kept: Kept[];
  memory: { saving: boolean; last: { id: string; text: string; at: number } | null };
}

export const LEVELS: Record<Level, { name: string; about: string }> = {
  ask: { name: "Ask first", about: "Reads your folders and the web. Every change waits for your OK." },
  folder: { name: "Folder access", about: "Edits files in its folders by itself. Commands, deletes, apps and anything outside them wait for your OK." },
  full: { name: "Full access", about: "Does everything by itself: files, commands and apps. It sends messages without asking, and only checks with you before buying or paying." },
};

export const isLive = (s: RunStatus) => s === "running" || s === "waiting" || s === "queued";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

export function describeSchedule(s: Schedule): string {
  if (s.repeat === "once") return "Once";
  if (s.repeat === "hours") return s.every === 1 ? "Every hour" : `Every ${s.every} hours`;
  const when = s.repeat === "daily" ? "Every day" : s.repeat === "weekdays" ? "Weekdays" : `Every ${DAYS[s.day ?? 0]}`;
  return `${when} at ${s.time}`;
}

export function formatWhen(seconds: number): string {
  const date = new Date(seconds * 1000);
  const time = date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  const today = new Date();
  const days = Math.round((new Date(date).setHours(0, 0, 0, 0) - today.setHours(0, 0, 0, 0)) / 86_400_000);
  if (days === 0) return `today ${time}`;
  if (days === 1) return `tomorrow ${time}`;
  if (days === -1) return `yesterday ${time}`;
  return `${date.toLocaleDateString(undefined, { day: "numeric", month: "short" })} ${time}`;
}

/** Follows the agent's state, and the open run's steps. Slower when nothing is happening. */
export function useAgent(openRun: string | null, watching: boolean, still: boolean) {
  const [state, setState] = useState<AgentState | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const rev = useRef(-1);
  const loaded = useRef<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const next = await api<AgentState & { same?: boolean }>(`/agent/state?rev=${rev.current}`);
      const changed = !next.same;
      if (changed) { rev.current = next.rev; setState(next); }
      if (openRun && watching && (changed || loaded.current !== openRun)) {
        const data = await api<Run>(`/agent/runs/${openRun}`);
        loaded.current = openRun;
        setRun(data);
        if (!data.seen && !isLive(data.status)) await api(`/agent/runs/${openRun}/seen`, "POST");
      }
    } catch {
      rev.current = -1; // the engine is starting, or this run was deleted
    }
  }, [openRun, watching]);

  const busy = state?.runs.some((r) => isLive(r.status)) ?? false;
  useEffect(() => {
    let timer = 0;
    let stopped = false;
    const tick = async () => {
      await refresh();
      if (!stopped) timer = window.setTimeout(tick, still ? 4000 : busy ? (watching ? 500 : 1500) : 2500);
    };
    void tick();
    return () => { stopped = true; clearTimeout(timer); };
  }, [refresh, busy, watching, still]);

  return { state, run: run?.id === openRun ? run : null, refresh };
}
