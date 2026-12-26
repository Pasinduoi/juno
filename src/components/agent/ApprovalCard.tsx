import { useState } from "react";
import type { Approval } from "../../lib/agent";
import { api } from "../../lib/api";

const ASKS: Record<string, string> = {
  powershell: "Run this command?", trash_file: "Move this to the Recycle Bin?", write: "Write this file?",
  edit: "Change this file?", read: "Read this file?", move_file: "Move this?", web_fetch: "Open this page?",
  list_files: "Look in this folder?", find_files: "Search this folder?",
  send: "Send this?", see_window: "Look at this app?", open_app: "Open this app?", click: "Click this?",
  type_text: "Type this?", fill_form: "Fill this in?", press_keys: "Press this?", scroll: "Use this app?",
};

/** One question from the agent. It waits as long as it needs to. */
export function ApprovalCard({ approval, onAnswered }: { approval: Approval; onAnswered: () => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const answer = async (decision: "allow" | "allow_run" | "deny") => {
    setBusy(true);
    try {
      await api(`/agent/approvals/${approval.id}`, "POST", { decision, note });
      onAnswered();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't send your answer.");
      setBusy(false);
    }
  };

  return (
    <section className="rise border border-red bg-sheet" aria-label="Needs your OK">
      <div className="flex items-start gap-3 px-5 pt-4">
        <span className="beacon mt-2" />
        <div className="min-w-0">
          <h3 className="font-serif text-[26px] leading-tight">{ASKS[approval.tool] ?? "Allow this?"}</h3>
          <p className="mt-0.5 text-[13px] text-ink-2">{approval.reason}</p>
        </div>
      </div>
      <pre className="mx-5 mt-3 max-h-56 overflow-auto whitespace-pre-wrap break-all bg-slab px-4 py-3 font-mono text-[13px] leading-relaxed text-on-slab select-text">{approval.target}</pre>
      {approval.detail && (
        <details className="mx-5 mt-2 text-[13px]">
          <summary className="cursor-pointer py-1 text-ink-2 hover:text-red">Show what it wants to write</summary>
          <pre className="mt-1 max-h-72 overflow-auto whitespace-pre-wrap break-words border border-rule bg-paper p-3 font-mono text-[12px] select-text">{approval.detail}{approval.cut && "\n[Cut here. The full text is longer.]"}</pre>
        </details>
      )}
      <div className="flex flex-wrap items-center gap-2 px-5 py-4">
        <button type="button" disabled={busy} onClick={() => answer("allow")} className="btn">Allow once</button>
        <button type="button" disabled={busy} onClick={() => answer("allow_run")} title={approval.tool === "send" ? "Allows this exact message again during this task" : "Allows this again during this task"} className="btn btn-line">Allow for this task</button>
        <button type="button" disabled={busy} onClick={() => answer("deny")} className="btn btn-line">Refuse</button>
        <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="If you refuse, say what to do instead" aria-label="Note to the agent"
          onKeyDown={(e) => { if (e.key === "Enter" && note.trim()) void answer("deny"); }}
          className="field h-9 min-w-52 flex-1 px-3 text-[13px]" />
      </div>
      {error && <p role="alert" className="px-5 pb-4 text-[13px] text-red-deep">{error}</p>}
    </section>
  );
}
