import { invoke } from "@tauri-apps/api/core";
import { useEffect, useState } from "react";
import { isTauri } from "../lib/types";
import { Switch } from "./Switch";

interface Background { stays: boolean; starts: boolean }

/** Whether Juno goes on without its window, and whether it starts with Windows. */
export function BackgroundSettings() {
  const [now, setNow] = useState<Background | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { if (isTauri()) void invoke<Background>("background").then(setNow).catch(() => {}); }, []);
  if (!now) return <p className="text-[14px] text-ink-2">Only in the desktop app.</p>;

  const change = async (next: Partial<Background>) => {
    setError("");
    try { setNow(await invoke<Background>("set_background", next)); } catch { setError("Windows didn't save that. Try again."); }
  };
  return (
    <div className="flex flex-col gap-6">
      <Switch title="Keep running when I close the window" on={now.stays} onChange={(stays) => void change({ stays })}
        about={now.stays ? "Juno goes to the icons next to the clock. Schedules, reminders and “Juno” by voice go on." : "Closing the window ends Juno, with its schedules and reminders."} />
      <Switch title="Start with Windows" on={now.starts} onChange={(starts) => void change({ starts })}
        about={now.starts ? "Juno starts in the tray when you sign in, and loads the model." : "Juno only starts when you open it."} />
      {error && <p role="alert" className="text-[14px] text-red-deep">{error}</p>}
      <p className="max-w-[62ch] border-t border-rule pt-4 text-[13px] text-ink-2">
        While Juno runs, the model stays in memory and on the graphics card, also in the tray. Before a big game, right-click the icon next to the clock and choose <b>Quit Juno</b>.
      </p>
    </div>
  );
}
