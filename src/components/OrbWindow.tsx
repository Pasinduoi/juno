import { invoke } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { useEffect, useRef, type PointerEvent } from "react";
import { useAgent } from "../lib/agent";
import { api } from "../lib/api";
import { useTheme } from "../lib/theme";
import { isTauri } from "../lib/types";
import { useVoice } from "../lib/voice";
import { CloseGlyph } from "./Glyphs";
import { JunoOrb } from "./JunoOrb";

const call = (command: string, args?: Record<string, unknown>) => { if (isTauri()) void invoke(command, args).catch(() => {}); };

/** The small Juno on top of other windows, while you talk or when a reminder is due. */
export function OrbWindow() {
  useTheme();
  const { talk, converse, open } = useVoice(() => {});
  const { state, refresh } = useAgent(null, false, talk.phase === "off");  // it is mostly hidden, waiting
  useEffect(() => open(), [open]);

  const due = state?.reminders.find((r) => r.rang);
  const asking = state?.runs.some((r) => r.id === talk.run && r.status === "waiting");
  const on = talk.phase !== "off";
  const card = due || (on && (asking || talk.note));
  useEffect(() => { call("orb_size", { wide: Boolean(card) }); }, [card]);

  // A press talks, a drag moves the window.
  const from = useRef<{ x: number; y: number } | null>(null);
  const dragged = useRef(false);
  const down = (e: PointerEvent) => { from.current = { x: e.screenX, y: e.screenY }; dragged.current = false; };
  const move = (e: PointerEvent) => {
    if (!from.current || !(e.buttons & 1) || Math.hypot(e.screenX - from.current.x, e.screenY - from.current.y) < 5) return;
    from.current = null;
    dragged.current = true;
    if (isTauri()) void getCurrentWindow().startDragging().catch(() => {});
  };

  return (
    <div className="flex h-screen items-center justify-end gap-2 overflow-hidden text-ink" onPointerDown={down} onPointerMove={move}>
      {card && (
        <div role="status" className="rise flex max-h-[124px] min-w-0 flex-1 flex-col gap-2 border border-ink bg-paper p-3">
          {due ? (
            <>
              <p className="line-clamp-3 text-[14px] leading-5"><b>Reminder</b><br />{due.text}</p>
              <button type="button" className="btn self-start" onClick={() => void api(`/agent/reminders/${due.id}`, "DELETE").then(refresh, refresh)}>Done</button>
            </>
          ) : asking ? (
            <>
              <p className="text-[14px] leading-5"><b>I need your OK</b></p>
              <button type="button" className="btn self-start" onClick={() => call("show_main")}>Open Juno</button>
            </>
          ) : <p className="line-clamp-4 text-[13px] leading-5">{talk.note}</p>}
        </div>
      )}
      {(on || due) && (
        <div className="group relative size-[132px] shrink-0">
          <div className="absolute left-0 top-0 origin-top-left scale-[.44]">
            <JunoOrb phase={talk.phase} onPress={() => { if (!dragged.current) void converse("tap"); }} />
          </div>
          {on && (
            <button type="button" aria-label="End conversation" title="End conversation" onClick={() => void converse("end")}
              className="absolute right-3 top-3 flex size-6 items-center justify-center rounded-full border border-ink bg-paper opacity-0 transition-opacity hover:bg-red hover:text-sheet focus-visible:opacity-100 group-hover:opacity-100"><CloseGlyph size={12} /></button>
          )}
        </div>
      )}
    </div>
  );
}
