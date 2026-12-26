import { useEffect, useState } from "react";
import { api } from "../lib/api";

interface MemoryFile { id: string; kind: "topics" | "skills"; about: string; words: string[]; text: string }
interface Saved { always: string[]; habits: string[]; files: MemoryFile[]; folder: string; limits: { topics: number; skills: number; always: number } }

const message = (e: unknown) => (e instanceof Error ? e.message : "Couldn't save. Try again.");
const FIELD = "w-full border border-ink bg-sheet px-3 py-2 text-[14px]";

function Entry({ file, longest, onSaved }: { file: MemoryFile; longest: number; onSaved: (now: Saved) => void }) {
  const [edit, setEdit] = useState<{ about: string; words: string; text: string } | null>(null);
  const [error, setError] = useState("");
  const act = async (call: Promise<Saved>) => {
    setError("");
    try { onSaved(await call); setEdit(null); } catch (e) { setError(message(e)); }
  };
  return (
    <li className="border-t border-rule py-3">
      {edit ? (
        <form className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); void act(api<Saved>("/agent/memory", "PUT", { id: file.id, about: edit.about, text: edit.text, words: edit.words.split(",") })); }}>
          <label className="text-[13px] font-bold">What it's about<input className={`${FIELD} mt-1 font-normal`} value={edit.about} maxLength={80} onChange={(e) => setEdit({ ...edit, about: e.target.value })} /></label>
          <label className="text-[13px] font-bold">Words that bring it up<input className={`${FIELD} mt-1 font-normal`} value={edit.words} onChange={(e) => setEdit({ ...edit, words: e.target.value })} /></label>
          <label className="text-[13px] font-bold">{file.kind === "skills" ? "Steps" : "What Juno knows"}
            <textarea className={`${FIELD} mt-1 min-h-28 font-normal leading-relaxed`} value={edit.text} maxLength={longest} onChange={(e) => setEdit({ ...edit, text: e.target.value })} /></label>
          <div className="flex gap-2"><button type="submit" className="btn">Save</button><button type="button" className="btn btn-line" onClick={() => setEdit(null)}>Cancel</button></div>
        </form>
      ) : (
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1 select-text">
            <p className="text-[14px] font-bold">{file.about}</p>
            <p className="mt-1 whitespace-pre-wrap break-words text-[14px]">{file.text}</p>
            <p className="mt-1 text-[13px] text-ink-2">Comes up with: {file.words.join(", ")}</p>
          </div>
          <button type="button" className="btn btn-line shrink-0" aria-label={`Edit ${file.about}`} onClick={() => setEdit({ about: file.about, words: file.words.join(", "), text: file.text })}>Edit</button>
          <button type="button" className="btn btn-line shrink-0" aria-label={`Delete ${file.about}`} onClick={() => void act(api<Saved>(`/agent/memory/${file.id.split("/").map(encodeURIComponent).join("/")}`, "DELETE"))}>Delete</button>
        </div>
      )}
      {error && <p role="alert" className="mt-2 text-[14px] text-red-deep">{error}</p>}
    </li>
  );
}

/** A few plain lines, edited together. */
function Lines({ id, title, about, empty, lines, onSaved }: { id: "always" | "habits"; title: string; about?: string; empty: string; lines: string[]; onSaved: (now: Saved) => void }) {
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState("");
  const save = async () => {
    setError("");
    try { onSaved(await api<Saved>("/agent/memory", "PUT", { id, facts: (text ?? "").split("\n") })); setText(null); } catch (e) { setError(message(e)); }
  };
  return (
    <>
      <h4 className="mb-2 mt-8 text-[14px] font-bold">{title}</h4>
      {about && <p className="-mt-1 mb-2 text-[14px] text-ink-2">{about}</p>}
      {text === null ? (
        <div className="flex items-start gap-3">
          {lines.length
            ? <ul className="min-w-0 flex-1 list-disc pl-5 text-[14px] select-text">{lines.map((f) => <li key={f}>{f}</li>)}</ul>
            : <p className="flex-1 text-[14px] text-ink-2">{empty}</p>}
          <button type="button" className="btn btn-line shrink-0" aria-label={`Edit: ${title}`} onClick={() => setText(lines.join("\n"))}>Edit</button>
        </div>
      ) : (
        <form className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); void save(); }}>
          <textarea aria-label={`${title}, one on each line`} className={`${FIELD} min-h-28 leading-relaxed`} value={text} onChange={(e) => setText(e.target.value)} placeholder="One on each line" />
          <div className="flex gap-2"><button type="submit" className="btn">Save</button><button type="button" className="btn btn-line" onClick={() => setText(null)}>Cancel</button></div>
        </form>
      )}
      {error && <p role="alert" className="mt-2 text-[14px] text-red-deep">{error}</p>}
    </>
  );
}

/** Everything Juno remembers. `rev` changes when Juno itself saves something. */
export function MemorySettings({ saving, rev, onChanged }: { saving: boolean; rev: string; onChanged: () => void }) {
  const [saved, setSaved] = useState<Saved | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<Saved>("/agent/memory").then(setSaved, () => setError("Juno's memory couldn't be loaded. Close Settings and try again."));
  }, [rev]);

  const update = (now: Saved) => { setSaved(now); onChanged(); };
  const switchSaving = async (on: boolean) => {
    setError("");
    try { await api("/agent/memory/saving", "PUT", { saving: on }); onChanged(); } catch (e) { setError(message(e)); }
  };
  if (!saved) return <p className="text-[14px] text-ink-2">{error || "Loading"}</p>;

  const list = (kind: MemoryFile["kind"], title: string, empty: string) => {
    const files = saved.files.filter((f) => f.kind === kind);
    return (
      <>
        <h4 className="mb-2 mt-8 text-[14px] font-bold">{title}</h4>
        {files.length ? <ul>{files.map((f) => <Entry key={f.id} file={f} longest={saved.limits[kind]} onSaved={update} />)}</ul> : <p className="text-[14px] text-ink-2">{empty}</p>}
      </>
    );
  };
  return (
    <>
      <label className="flex cursor-pointer items-center gap-3 text-[14px]">
        <input type="checkbox" role="switch" checked={saving} onChange={(e) => void switchSaving(e.target.checked)} className="switch" />
        <span><b>Save new memories</b><br /><span className="text-ink-2">{saving ? "When you ask, and by itself after a task." : "Juno still uses what is here, but saves nothing new."}</span></span>
      </label>
      {error && <p role="alert" className="mt-3 text-[14px] text-red-deep">{error}</p>}

      <Lines id="always" title="Always known" empty="Nothing yet. Good for your name, or how you like answers." lines={saved.always} onSaved={update} />
      <Lines id="habits" title="Your habits" about="What Juno teases you about in the Voice tab. It only notes what your own words show." empty="Nothing yet. Add some yourself, if you dare." lines={saved.habits} onSaved={update} />
      {list("topics", "Topics", "Nothing yet. Say “remember that…” to the agent or in the Voice tab.")}
      {list("skills", "Skills", "Nothing yet. After a task that worked, say “remember how to do this”.")}
      <p className="mt-8 border-t border-rule pt-4 text-[13px] text-ink-2 select-text">These are text files on this PC, in <span className="break-all font-mono text-[12px]">{saved.folder}</span>. Changes count from the next task or conversation.</p>
    </>
  );
}
