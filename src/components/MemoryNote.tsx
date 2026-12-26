import { useEffect, useState } from "react";
import type { AgentState } from "../lib/agent";
import { api } from "../lib/api";
import { CloseGlyph } from "./Glyphs";

const SHOWN = 12_000;

type Change = NonNullable<AgentState["memory"]["last"]>;

function Note({ change, onChanged }: { change: Change; onChanged: () => void }) {
  const [gone, setGone] = useState(false);
  const [error, setError] = useState("");
  const [held, setHeld] = useState(false);

  useEffect(() => {
    if (held) return;
    const timer = window.setTimeout(() => setGone(true), SHOWN);
    return () => clearTimeout(timer);
  }, [held]);

  if (gone) return null;
  const undo = async () => {
    try { await api(`/agent/memory/undo/${change.id}`, "POST"); setGone(true); onChanged(); } catch (e) { setError(e instanceof Error ? e.message : "That didn't work. Change it in the memory folder."); }
  };
  return (
    <div role="status" onMouseEnter={() => setHeld(true)} onMouseLeave={() => setHeld(false)} onFocus={() => setHeld(true)} onBlur={() => setHeld(false)}
      className="rise fixed bottom-6 right-6 z-50 flex max-w-sm items-center gap-3 border border-ink bg-paper p-3 pl-4">
      <p className="line-clamp-3 min-w-0 flex-1 text-[14px] leading-5">{error || change.text}</p>
      {!error && <button type="button" className="btn shrink-0" onClick={() => void undo()}>Undo</button>}
      <button type="button" aria-label="Close" className="icon-btn shrink-0" onClick={() => setGone(true)}><CloseGlyph /></button>
    </div>
  );
}

/** Says for a moment what Juno just remembered or forgot, with an Undo. */
export const MemoryNote = ({ last, onChanged }: { last: Change | null; onChanged: () => void }) =>
  last && <Note key={last.id} change={last} onChanged={onChanged} />;
