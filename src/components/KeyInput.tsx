import { useState, type KeyboardEvent } from "react";

const NAMES: Record<string, string> = {
  Space: "space", Insert: "insert", Delete: "delete", Home: "home", End: "end", PageUp: "pageup", PageDown: "pagedown", Pause: "pause",
  ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Backquote: "`", Minus: "-", Equal: "=", BracketLeft: "[",
  BracketRight: "]", Backslash: "\\", Semicolon: ";", Quote: "'", Comma: ",", Period: ".", Slash: "/",
};

function keyName(code: string): string {
  const plain = /^(?:Key|Digit)(\w)$/.exec(code) ?? /^(F\d+)$/.exec(code);
  if (plain) return plain[1].toLowerCase();
  const pad = /^Numpad(\d)$/.exec(code);
  return pad ? `num${pad[1]}` : NAMES[code] ?? "";
}

const shown = (keys: string) => keys.split("+").map((k) => (k.length > 1 ? k[0].toUpperCase() + k.slice(1) : k.toUpperCase())).join(" + ");

/** A keyboard shortcut you set by pressing it. */
export function KeyInput({ label, value, taken, onChange }: { label: string; value: string; taken: boolean; onChange: (keys: string) => void }) {
  const [waiting, setWaiting] = useState(false);
  const press = (e: KeyboardEvent) => {
    if (!waiting || e.key === "Tab") return;
    e.preventDefault();
    e.stopPropagation();
    if (e.key === "Escape") { setWaiting(false); return; }
    const key = keyName(e.code);
    if (!key) return; // only Ctrl, Alt or Shift so far
    setWaiting(false);
    onChange([e.ctrlKey && "ctrl", e.altKey && "alt", e.shiftKey && "shift", e.metaKey && "win", key].filter(Boolean).join("+"));
  };
  return (
    <div className="flex items-center gap-4 text-[14px]">
      <span className="w-28 font-bold">{label}</span>
      <button type="button" onClick={() => setWaiting(true)} onKeyDown={press} onBlur={() => setWaiting(false)} aria-label={`${label}: ${value ? shown(value) : "none"}. Press to change`}
        className={`h-9 min-w-44 border px-3 text-left text-[13px] font-medium transition-colors ${waiting ? "border-red text-red-deep" : "border-ink hover:bg-shade"}`}>
        {waiting ? "Press the new keys" : value ? shown(value) : "None"}
      </button>
      {value && !waiting && <button type="button" onClick={() => onChange("")} className="text-[13px] text-ink-2 underline underline-offset-4 hover:text-red">Remove</button>}
      {taken && value && <span className="text-[13px] text-red-deep">Another app uses this one.</span>}
    </div>
  );
}
