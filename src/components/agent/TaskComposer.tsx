import { useEffect, useState } from "react";
import type { AgentState, Level, Repeat, Schedule, TaskItem } from "../../lib/agent";
import { api } from "../../lib/api";
import { CloseGlyph, FileGlyph, FolderGlyph } from "../Glyphs";
import { FolderPicker } from "./FolderPicker";
import { LevelPicker } from "./LevelPicker";
import { TaskOrbit } from "./TaskOrbit";

const IDEAS = [
  { name: "Tidy a folder", text: "Sort the files in this folder into subfolders by type, then list what you moved." },
  { name: "Research a topic", text: "Search the web for the latest on [topic]. Read the best three sources and save a one-page summary with links to research.md." },
  { name: "Morning briefing", text: "Look up today's weather in [city] and the main headlines about [topic]. Save a short briefing to briefing.md." },
];

const REPEATS: { id: Repeat | "now"; name: string }[] = [
  { id: "now", name: "Now" }, { id: "once", name: "Later, once" }, { id: "hours", name: "Every few hours" },
  { id: "daily", name: "Every day" }, { id: "weekdays", name: "Weekdays" }, { id: "weekly", name: "Every week" },
];
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

const localInput = (ms: number) => new Date(ms - new Date().getTimezoneOffset() * 60_000).toISOString().slice(0, 16);

interface Props {
  state: AgentState;
  editing: Schedule | null;
  onDone: (runId: string | null) => void;
  onCancelEdit: () => void;
  onOpen: (runId: string) => void;
  dropped: TaskItem[];
  onDropped: (items: TaskItem[]) => void;
}

export function TaskComposer({ state, editing, onDone, onCancelEdit, onOpen, dropped, onDropped }: Props) {
  const [task, setTask] = useState(editing?.task ?? "");
  const [folders, setFolders] = useState(editing?.folders ?? state.settings.folders);
  const [level, setLevel] = useState<Level>(editing?.level ?? state.settings.level);
  const [repeat, setRepeat] = useState<Repeat | "now">(editing?.repeat ?? "now");
  const [time, setTime] = useState(editing?.time ?? "08:00");
  const [day, setDay] = useState(editing?.day ?? 0);
  const [every, setEvery] = useState(editing?.every ?? 3);
  const [at, setAt] = useState(() => localInput(editing?.at ? editing.at * 1000 : Date.now() + 3_600_000));
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);
  const [kept, setKept] = useState(editing?.files ?? []); // a schedule's own
  const files = [...kept, ...dropped.map((d) => d.path)];

  // A dropped folder is one to work in, and the task starts there.
  const newFolders = dropped.filter((d) => d.folder).map((d) => d.path).join("\n");
  useEffect(() => {
    const added = newFolders.split("\n").filter(Boolean);
    if (added.length) setFolders((had) => [...added, ...had.filter((f) => !added.includes(f))]);
  }, [newFolders]);
  const takeOut = (item: TaskItem) => {
    onDropped(dropped.filter((d) => d !== item));
    if (item.folder) setFolders((had) => { const left = had.filter((f) => f !== item.path); return left.length ? left : state.settings.folders; });
  };

  // Juno reads its instructions while the user types, so the task starts sooner.
  const started = task.trim().length > 2 && repeat === "now" && !editing;
  useEffect(() => {
    if (started) void api("/agent/prepare", "POST", { folders, level }).catch(() => undefined);
  }, [started, folders, level]);

  const submit = async () => {
    setError("");
    setSending(true);
    try {
      if (repeat === "now") {
        const { id } = await api<{ id: string }>("/agent/runs", "POST", { task, folders, level, files });
        onDone(id);
      } else {
        await api("/agent/schedules", "PUT", {
          id: editing?.id, task, files, folders, level, repeat, enabled: true, time, day, every, at: new Date(at).getTime() / 1000,
        });
        onDone(null);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't start the task.");
    } finally {
      setSending(false);
    }
  };

  return (
    <form className={`mx-auto w-full max-w-3xl px-6 py-10 ${editing ? "" : "grid gap-x-10 gap-y-7 @xl:grid-cols-[minmax(0,1fr)_19rem] @xl:py-8 @6xl:max-w-6xl @6xl:grid-cols-[minmax(0,1fr)_30rem] @6xl:grid-rows-[auto_1fr] @6xl:gap-x-16 @6xl:py-12"}`} onSubmit={(e) => { e.preventDefault(); void submit(); }}>
      <h2 className="rise self-center font-serif text-[clamp(2rem,4.2vw,3.1rem)] leading-[1.02] @6xl:self-end">
        {editing ? "Change this schedule" : <>What should I do <i className="block">while you're away?</i></>}
      </h2>
      {!editing && (
        <div className="fade mx-auto w-full max-w-[19rem] @6xl:row-span-2 @6xl:max-w-none"><TaskOrbit runs={state.runs} onOpen={onOpen} /></div>
      )}

      <div className="min-w-0 @xl:col-span-2 @6xl:col-span-1">
      <textarea autoFocus value={task} onChange={(e) => setTask(e.target.value)} rows={4} aria-label="Task"
        onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); void submit(); } }}
        placeholder={files.length ? "What should I do with this?" : "Describe the task, or drop files and folders here"}
        className={`field rise w-full ${editing ? "mt-7 " : ""} resize-y px-4 py-3 text-[15px] leading-relaxed`} style={{ animationDelay: "60ms" }} />

      {files.length > 0 && (
        <ul aria-label="Files for this task" className="mt-2 flex max-h-40 flex-wrap gap-2 overflow-y-auto">
          {[...kept.map((path): TaskItem => ({ path, name: path.split(/[\\/]/).pop() ?? path, folder: false })), ...dropped].map((item) => (
            <li key={item.path} title={item.path} className="flex h-8 max-w-full items-center gap-2 border border-rule bg-sheet pl-2 text-[13px]">
              {item.folder ? <FolderGlyph size={15} className="shrink-0 text-ink-3" /> : <FileGlyph size={15} className="shrink-0 text-ink-3" />}
              <span className="max-w-56 truncate">{item.name}</span>
              <button type="button" aria-label={`Remove ${item.name}`} onClick={() => (kept.includes(item.path) ? setKept(kept.filter((k) => k !== item.path)) : takeOut(item))}
                className="flex h-full w-7 items-center justify-center text-ink-3 hover:text-red"><CloseGlyph size={13} /></button>
            </li>
          ))}
        </ul>
      )}

      {!editing && !task && !files.length && (
        <div className="fade mt-2 flex flex-wrap gap-x-5 gap-y-1 text-[13px]">
          {IDEAS.map((idea) => (
            <button key={idea.name} type="button" onClick={() => setTask(idea.text)} className="py-1 text-ink-2 underline decoration-rule underline-offset-4 hover:text-red">{idea.name}</button>
          ))}
        </div>
      )}

      <dl className="rise mt-8 divide-y divide-rule border-y border-rule text-[14px]" style={{ animationDelay: "120ms" }}>
        <div className="grid gap-2 py-4 sm:grid-cols-[7.5rem_1fr]">
          <dt className="pt-1 font-semibold">Folders</dt>
          <dd><FolderPicker folders={folders} onChange={setFolders} /></dd>
        </div>
        <div className="grid gap-2 py-4 sm:grid-cols-[7.5rem_1fr]">
          <dt className="pt-1 font-semibold">Permission</dt>
          <dd><LevelPicker value={level} onChange={setLevel} /></dd>
        </div>
        <div className="grid gap-2 py-4 sm:grid-cols-[7.5rem_1fr]">
          <dt className="pt-1 font-semibold">When</dt>
          <dd>
            <div className="flex flex-wrap items-center gap-2">
              <select value={repeat} onChange={(e) => setRepeat(e.target.value as Repeat | "now")} aria-label="When to run" className="field h-8 px-2 text-[13px]">
                {REPEATS.filter((r) => !editing || r.id !== "now").map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
              </select>
              {repeat === "once" && <input type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} aria-label="Date and time" className="field h-8 px-2 text-[13px]" />}
              {repeat === "weekly" && (
                <select value={day} onChange={(e) => setDay(Number(e.target.value))} aria-label="Day" className="field h-8 px-2 text-[13px]">
                  {DAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}
                </select>
              )}
              {(repeat === "daily" || repeat === "weekdays" || repeat === "weekly") && (
                <input type="time" required value={time} onChange={(e) => setTime(e.target.value)} aria-label="Time" className="field h-8 px-2 text-[13px]" />
              )}
              {repeat === "hours" && (
                <label className="flex items-center gap-2 text-[13px]">every
                  <input type="number" min={1} max={168} required value={every} onChange={(e) => setEvery(Number(e.target.value))} className="field h-8 w-16 px-2" />hours
                </label>
              )}
            </div>
            {repeat !== "now" && <p className="mt-2 text-[13px] text-ink-2">Runs while Juno is open and the PC is awake. If it's missed, it runs once when you're back.</p>}
          </dd>
        </div>
      </dl>

      {error && <p role="alert" className="mt-4 text-[14px] font-medium text-red-deep">{error}</p>}
      {!state.installed && <p className="mt-4 text-[14px] text-red-deep">The agent engine (Pi) isn't installed, so tasks can't run.</p>}
      {state.installed && !state.usable && <p className="mt-4 text-[14px] text-ink-2">Tasks wait in line until the model is ready.</p>}

      <div className="mt-6 flex items-center gap-3">
        <button type="submit" disabled={!task.trim() || sending} className="btn min-h-11 px-6">
          {repeat === "now" ? "Start task" : editing ? "Save schedule" : "Schedule task"}
        </button>
        {editing && <button type="button" onClick={onCancelEdit} className="btn btn-line min-h-11">Cancel</button>}
      </div>
      </div>
    </form>
  );
}
