import { useState } from "react";
import { api } from "../lib/api";
import { Switch } from "./Switch";

/** Whether Juno saves, and the way to its files. What it remembers is only shown there. */
export function MemorySettings({ saving, onChanged }: { saving: boolean; onChanged: () => void }) {
  const [error, setError] = useState("");
  const act = async (call: Promise<unknown>) => {
    setError("");
    try { await call; onChanged(); } catch (e) { setError(e instanceof Error ? e.message : "That didn't work. Try again."); }
  };
  return (
    <>
      <Switch title="Save new memories" on={saving} onChange={(on) => void act(api("/agent/memory/saving", "PUT", { saving: on }))}
        about={saving ? "When you ask, and by itself after a task." : "Juno still uses what it knows, but saves nothing new."} />
      <h4 className="mb-2 mt-8 text-[14px] font-bold">Memory files</h4>
      <p className="mb-3 text-[14px] text-ink-2">Everything Juno remembers is in text files on this PC. Read, change or delete them there. Changes count from the next task or conversation.</p>
      <button type="button" className="btn btn-line" onClick={() => void act(api("/agent/memory/folder", "POST"))}>Open folder</button>
      {error && <p role="alert" className="mt-3 text-[14px] text-red-deep">{error}</p>}
    </>
  );
}
