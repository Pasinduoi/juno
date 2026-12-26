import { useState } from "react";
import { describeSchedule, formatWhen, isLive, type AgentState, type Run, type TaskItem, type RunSummary, type Schedule } from "../../lib/agent";
import { api } from "../../lib/api";
import { CloseGlyph, PlusGlyph } from "../Glyphs";
import { RunView } from "./RunView";
import { StatusMark, statusName } from "./StatusMark";
import { TaskComposer } from "./TaskComposer";

interface Props {
  state: AgentState | null;
  run: Run | null;
  openRun: string | null;
  onOpen: (id: string | null) => void;
  refresh: () => void;
  /** Files and folders for the next task. */
  dropped: TaskItem[];
  onDropped: (items: TaskItem[]) => void;
}

function RemoveButton({ label, onClick, className = "" }: { label: string; onClick: () => void; className?: string }) {
  return (
    <button type="button" aria-label={label} title={label} onClick={onClick}
      className={`flex h-6 w-6 shrink-0 items-center justify-center text-ink-3 opacity-50 transition-opacity hover:text-red focus-visible:opacity-100 group-hover:opacity-100 ${className}`}><CloseGlyph size={13} /></button>
  );
}

function RunRow({ run, open, onOpen, onDelete }: { run: RunSummary; open: boolean; onOpen: () => void; onDelete?: () => void }) {
  return (
    <div className={`group flex items-start border-l-2 transition-colors ${open ? "border-red bg-sheet" : "border-transparent hover:bg-shade"}`}>
    <button type="button" onClick={onOpen} aria-current={open} className={`flex min-w-0 flex-1 items-start gap-2 py-2.5 pl-4 text-left ${onDelete ? "pr-1" : "pr-4"}`}>
      <span className="flex h-5 w-4 shrink-0 items-center justify-center"><StatusMark status={run.status} /></span>
      <span className="min-w-0 flex-1">
        <span className={`line-clamp-2 text-[14px] leading-5 ${run.seen || isLive(run.status) ? "" : "font-bold"}`}>{run.task}</span>
        <span className={`mt-0.5 block truncate text-[12px] ${run.status === "waiting" ? "font-semibold text-red-deep" : "text-ink-3"}`}>
          {run.status === "running" ? run.last || "Starting" : `${statusName[run.status]} · ${formatWhen(run.finished ?? run.created)}`}
        </span>
      </span>
    </button>
    {onDelete && <RemoveButton label="Delete this chat" onClick={onDelete} className="mr-2 mt-2" />}
    </div>
  );
}

export function AgentView({ state, run, openRun, onOpen, refresh, dropped, onDropped }: Props) {
  const [editing, setEditing] = useState<Schedule | null>(null);
  const [form, setForm] = useState(0); // a new key gives a fresh form
  const [error, setError] = useState("");

  if (!state) {
    return <div className="flex flex-1 items-center justify-center gap-3 text-[14px] text-ink-3"><span className="orbiter"><i /></span>Connecting to the agent</div>;
  }

  const act = async (call: Promise<unknown>) => {
    setError("");
    try { await call; refresh(); } catch (e) { setError(e instanceof Error ? e.message : "That didn't work. Try again."); }
  };
  const fresh = (schedule: Schedule | null) => { setEditing(schedule); setForm((n) => n + 1); onOpen(null); onDropped([]); };
  const live = state.runs.filter((r) => isLive(r.status)).sort((a, b) => Number(b.status === "waiting") - Number(a.status === "waiting"));
  const past = state.runs.filter((r) => !isLive(r.status));

  return (
    <div className="flex min-h-0 flex-1 max-md:flex-col">
      <aside className="flex w-72 shrink-0 flex-col border-r border-rule max-md:max-h-52 max-md:w-full max-md:border-b max-md:border-r-0">
        <div className="p-4">
          <button type="button" onClick={() => fresh(null)} className="btn w-full"><PlusGlyph size={15} />New task</button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto pb-4">
          {live.length > 0 && <h3 className="px-4 pb-1 pt-2 text-[13px] font-bold">Active</h3>}
          {live.map((r) => <RunRow key={r.id} run={r} open={r.id === openRun} onOpen={() => onOpen(r.id)} />)}

          {state.schedules.length > 0 && <h3 className="px-4 pb-1 pt-5 text-[13px] font-bold">Scheduled</h3>}
          {state.schedules.map((s) => (
            <div key={s.id} className="group flex items-start gap-2 px-4 py-2 hover:bg-shade">
              <input type="checkbox" checked={s.enabled} aria-label={`Run "${s.task.slice(0, 40)}" on schedule`} className="mt-1 h-4 w-4 accent-ink"
                onChange={(e) => (s.repeat === "once" && e.target.checked ? fresh(s) : void act(api("/agent/schedules", "PUT", { ...s, enabled: e.target.checked })))} />
              <button type="button" onClick={() => fresh(s)} className="min-w-0 flex-1 text-left">
                <span className="line-clamp-2 text-[14px] leading-5">{s.task}</span>
                <span className="mt-0.5 block text-[12px] text-ink-3">{describeSchedule(s)}{s.enabled && s.next ? `, next ${formatWhen(s.next)}` : s.repeat === "once" ? ", finished" : ", off"}</span>
              </button>
              <RemoveButton label="Delete schedule" onClick={() => void act(api(`/agent/schedules/${s.id}`, "DELETE"))} />
            </div>
          ))}

          {state.reminders.length > 0 && <h3 className="px-4 pb-1 pt-5 text-[13px] font-bold">Reminders</h3>}
          {state.reminders.map((r) => (
            <div key={r.id} className="group flex items-start gap-2 py-2 pl-4 pr-2 hover:bg-shade">
              <p className="min-w-0 flex-1 text-[14px] leading-5"><span className="line-clamp-2">{r.text}</span>
                <span className={`mt-0.5 block text-[12px] ${r.rang ? "font-semibold text-red-deep" : "text-ink-3"}`}>{r.rang ? "Now" : formatWhen(r.at)}</span></p>
              <RemoveButton label="Remove reminder" onClick={() => void act(api(`/agent/reminders/${r.id}`, "DELETE"))} />
            </div>
          ))}

          {past.length > 0 && <h3 className="px-4 pb-1 pt-5 text-[13px] font-bold">Finished</h3>}
          {past.map((r) => <RunRow key={r.id} run={r} open={r.id === openRun} onOpen={() => onOpen(r.id)}
            onDelete={() => { if (r.id === openRun) onOpen(null); void act(api(`/agent/runs/${r.id}`, "DELETE")); }} />)}
          {error && <p role="alert" className="px-4 pt-3 text-[13px] text-red-deep">{error}</p>}
        </div>
      </aside>
      <section className="@container relative min-h-0 min-w-0 flex-1 overflow-y-auto">
        {openRun
          ? run && <RunView key={run.id} run={run} onChanged={refresh} onDeleted={() => { onOpen(null); refresh(); }} />
          : <TaskComposer key={form} state={state} editing={editing} onCancelEdit={() => fresh(null)} onOpen={onOpen} dropped={dropped} onDropped={onDropped}
              onDone={(id) => { setEditing(null); onDropped([]); setForm((n) => n + 1); refresh(); if (id) onOpen(id); }} />}
      </section>
    </div>
  );
}
