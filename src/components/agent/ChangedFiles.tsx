import { useState } from "react";
import type { Change, Run } from "../../lib/agent";
import { api } from "../../lib/api";

/** Said by sidecar/undo.py when a file is newer than the task's work on it. */
const CHANGED_SINCE = "It changed again after the task.";

const what = (c: Change) =>
  c.undone ? "Put back"
  : c.left ? `Not put back. ${c.left}`
  : c.moved_from ? `Moved from ${c.moved_from}`
  : c.trashed ? "In the Recycle Bin"
  : c.original ? "Changed. Juno kept a copy from before" : "New file";

const count = (n: number) => `${n} file change${n === 1 ? "" : "s"}`;

/** What a finished task did to files, with a button to put them back. */
export function ChangedFiles({ run, act }: { run: Run; act: (call: Promise<unknown>) => Promise<void> }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const open = run.changed.filter((c) => !c.undone);
  const newer = open.filter((c) => c.left === CHANGED_SINCE).length;
  const tried = open.some((c) => c.left);
  const elsewhere = run.steps.some((s) => s.status === "done" && ["powershell", "click", "press_keys"].includes(s.tool ?? ""));

  const undo = async (force: boolean) => {
    setBusy(true);
    await act(api(`/agent/runs/${run.id}/undo`, "POST", { force }));
    setBusy(false);
    setAsking(false);
  };

  return (
    <section aria-label="Changed files" className="mt-6 border-t border-rule pt-3 text-[13px]">
      <div className="flex min-h-9 flex-wrap items-center gap-3">
        <h3 className="flex-1 font-semibold">{open.length ? count(open.length) : "All file changes undone"}</h3>
        {open.length > 0 && !asking && !tried && <button type="button" className="btn btn-line" onClick={() => setAsking(true)}>Undo changes</button>}
        {tried && !asking && <button type="button" disabled={busy} className="btn btn-line" onClick={() => void undo(false)}>Try again</button>}
        {newer > 0 && !asking && <button type="button" disabled={busy} className="btn btn-line" onClick={() => void undo(true)}>Put back anyway</button>}
      </div>
      {asking && (
        <div className="rise my-2 border border-ink bg-sheet p-4" role="group" aria-label="Undo changes">
          <p className="max-w-[60ch] text-[14px]">Juno puts these files back as they were before this task, and takes away the files it made. It keeps a copy of what it replaces.</p>
          <div className="mt-3 flex gap-2">
            <button type="button" autoFocus disabled={busy} className="btn" onClick={() => void undo(false)}>{busy ? "Putting back" : `Undo ${count(open.length)}`}</button>
            <button type="button" disabled={busy} className="btn btn-line" onClick={() => setAsking(false)}>Cancel</button>
          </div>
        </div>
      )}
      <ul className="mt-1 flex flex-col gap-2 select-text">
        {run.changed.map((c, i) => (
          <li key={i} className={c.undone ? "text-ink-3" : ""}>
            <span className="block break-all font-mono text-[12px]">{c.path}</span>
            <span className={`block break-all text-[12px] ${c.left && !c.undone ? "text-red-deep" : "text-ink-3"}`}>{what(c)}</span>
          </li>
        ))}
      </ul>
      {elsewhere && <p className="note mt-3">This task also ran commands or used apps. What those changed isn't listed and can't be undone here.</p>}
    </section>
  );
}
