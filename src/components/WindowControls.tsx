import { invoke } from "@tauri-apps/api/core";
import { useEffect, useState } from "react";
import { getCurrentWindow } from "@tauri-apps/api/window";

const button = "flex h-full w-[46px] items-center justify-center text-ink-2 transition-colors hover:bg-shade hover:text-ink";

/** Minimise, maximise and close, in place of the Windows title bar. Desktop app only. */
export function WindowControls() {
  const [maximized, setMaximized] = useState(false);

  useEffect(() => {
    const win = getCurrentWindow();
    const check = () => void win.isMaximized().then(setMaximized);
    check();
    const stop = win.onResized(check);
    return () => void stop.then((off) => off());
  }, []);

  const [stays, setStays] = useState(false);
  const look = () => void invoke<{ stays: boolean }>("background").then((b) => setStays(b.stays)).catch(() => {});

  const icon = (d: string) => (
    <svg width="11" height="11" viewBox="0 0 11 11" fill="none" stroke="currentColor" strokeWidth="1.1" aria-hidden><path d={d} /></svg>
  );
  // Above the settings window, so Juno can always be closed.
  return (
    <div className="fixed right-0 top-0 z-50 flex h-14">
      <button type="button" tabIndex={-1} aria-label="Minimise" title="Minimise" className={button}
        onClick={() => void getCurrentWindow().minimize()}>{icon("M.5 5.500h10")}</button>
      <button type="button" tabIndex={-1} aria-label={maximized ? "Restore" : "Maximise"} title={maximized ? "Restore" : "Maximise"} className={button}
        onClick={() => void getCurrentWindow().toggleMaximize()}>{icon(maximized ? "M.5 3h7.500v7.500H.5zM3 3V.5h7.500V8H8" : "M.5.5h10v10H.5z")}</button>
      <button type="button" tabIndex={-1} aria-label="Close" title={stays ? "Close. Juno keeps running next to the clock" : "Close"} className={button.replace("hover:bg-shade hover:text-ink", "hover:bg-red hover:text-sheet")}
        onPointerEnter={look} onClick={() => void getCurrentWindow().close()}>{icon("M.5.5l10 10M10.500.5l-10 10")}</button>
    </div>
  );
}
