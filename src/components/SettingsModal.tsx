import React, { useEffect, useState } from "react";
import { formatWhen, type AgentState, type Level } from "../lib/agent";
import { api } from "../lib/api";
import { THEMES, type Theme } from "../lib/theme";
import { FolderPicker } from "./agent/FolderPicker";
import { LevelPicker } from "./agent/LevelPicker";
import type { VoiceControls } from "../lib/voice";
import { AwaySettings } from "./AwaySettings";
import { BackgroundSettings } from "./BackgroundSettings";
import { CloseGlyph } from "./Glyphs";
import { MemorySettings } from "./MemorySettings";
import { VoiceSettings } from "./VoiceSettings";

const CATEGORIES = [
  { id: "model", label: "Model" },
  { id: "agent", label: "Agent" },
  { id: "memory", label: "Memory" },
  { id: "voice", label: "Voice" },
  { id: "background", label: "Background" },
  { id: "away", label: "Away" },
  { id: "look", label: "Look" },
] as const;
type CategoryId = (typeof CATEGORIES)[number]["id"];

const Heading: React.FC<{ title: string; about: string }> = ({ title, about }) => (
  <header className="mb-6">
    <h3 className="font-serif text-[34px] leading-none">{title}</h3>
    <p className="mt-2 max-w-[60ch] text-[14px] text-ink-2">{about}</p>
  </header>
);

/** Defaults for new tasks. Tasks and schedules that already exist keep their own. */
function AgentSettings({ agent, onChanged }: { agent: AgentState; onChanged: () => void }) {
  const [error, setError] = useState("");
  const save = async (folders: string[], level: Level) => {
    setError("");
    try {
      await api("/agent/settings", "PUT", { folders, level });
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save. Try again.");
    }
  };
  const act = async (call: Promise<unknown>) => {
    setError("");
    try { await call; onChanged(); } catch (e) { setError(e instanceof Error ? e.message : "That didn't work. Try again."); }
  };
  const { folders, level } = agent.settings;
  return (
    <>
      <Heading title="Agent" about="Where new tasks can work, and what they can do without asking. You can change both for each task." />
      <h4 className="mb-2 text-[14px] font-bold">Folders</h4>
      <FolderPicker folders={folders} onChange={(f) => save(f, level)} />
      <h4 className="mb-2 mt-7 text-[14px] font-bold">Permission</h4>
      <LevelPicker value={level} onChange={(l) => save(folders, l)} />
      {agent.kept.length > 0 && (
        <>
          <h4 className="mb-1 mt-7 text-[14px] font-bold">Deleted tasks</h4>
          <p className="mb-3 max-w-[62ch] text-[13px] text-ink-2">For 30 days after you delete a task, you can still put its files back.</p>
          <ul className="flex flex-col border-t border-rule">
            {agent.kept.map((k) => (
              <li key={k.id} className="flex flex-wrap items-center gap-2 border-b border-rule py-2 text-[14px]">
                <span className="min-w-[12rem] flex-1"><span className="line-clamp-1">{k.task}</span>
                  <span className={`block text-[12px] ${k.left ? "text-red-deep" : "text-ink-3"}`}>
                    {k.left ? `${k.left} not put back, because newer files are there or it was no longer possible` : `${k.files} file change${k.files === 1 ? "" : "s"}, deleted ${formatWhen(k.deleted)}`}</span></span>
                <button type="button" className="btn btn-line" onClick={() => void act(api(`/agent/runs/${k.id}/undo`, "POST", { force: k.left > 0 }))}>{k.left ? "Put back anyway" : "Undo changes"}</button>
                <button type="button" className="btn btn-line" onClick={() => void act(api(`/agent/kept/${k.id}`, "DELETE"))}>Delete copies</button>
              </li>
            ))}
          </ul>
        </>
      )}
      {error && <p role="alert" className="mt-4 text-[14px] text-red-deep">{error}</p>}
      <p className="mt-7 max-w-[62ch] border-t border-rule pt-4 text-[13px] text-ink-2">
        Passwords, keys and Windows files are always off limits to its file tools. With Full access they can also look in app data, except where sign-ins are kept. Commands can reach everything you can, so read the ones it asks about.
      </p>
    </>
  );
}

interface SettingsModalProps {
  open: boolean;
  onClose: () => void;
  modelPath: string;
  switchingModel: boolean;
  engine?: string | null;
  streaming: boolean;
  onPickModel: () => void;
  theme: Theme;
  onTheme: (theme: Theme) => void;
  agent: AgentState | null;
  onAgentChanged: () => void;
  voice: VoiceControls;
}

export const SettingsModal: React.FC<SettingsModalProps> = ({
  open,
  onClose,
  modelPath,
  switchingModel,
  engine,
  streaming,
  onPickModel,
  theme,
  onTheme,
  agent,
  onAgentChanged,
  voice,
}) => {
  const [category, setCategory] = useState<CategoryId>("model");

  // Close on Escape.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const modelName = modelPath ? modelPath.split(/[\\/]/).pop() || modelPath : "No model chosen";

  return (
    <div
      inert={!open}
      className={`fixed inset-0 z-40 flex items-center justify-center p-4 transition-opacity duration-200 ${open ? "opacity-100" : "pointer-events-none opacity-0"}`}
      role="dialog"
      aria-modal="true"
      aria-label="Settings"
    >
      <div onClick={onClose} className="absolute inset-0 bg-scrim" />
      <div className={`paper relative flex h-[82vh] max-h-[680px] w-full max-w-4xl flex-col border border-ink transition-transform duration-300 ease-orbit sm:flex-row ${open ? "" : "translate-y-3"}`}>
        <nav aria-label="Settings" className="flex shrink-0 overflow-x-auto border-ink max-sm:border-b sm:w-48 sm:flex-col sm:border-r">
          <h2 className="wide px-5 py-5 text-[15px] max-sm:hidden">Settings</h2>
          {CATEGORIES.map((c) => (
            <button key={c.id} type="button" onClick={() => setCategory(c.id)} aria-current={category === c.id}
              className={`shrink-0 px-5 py-2.5 text-left text-[14px] transition-colors ${category === c.id ? "bg-ink font-semibold text-paper" : "text-ink-2 hover:bg-shade hover:text-ink"}`}>
              {c.label}
            </button>
          ))}
        </nav>
        <button type="button" onClick={onClose} aria-label="Close settings" className="icon-btn absolute right-3 top-3 z-10"><CloseGlyph /></button>

        <div className="min-h-0 flex-1 overflow-y-auto p-7 pr-14">
          <div key={category} className="rise">
            {category === "model" && (
              <>
                <Heading title="Model" about="The AI model on this PC that answers you and runs the agent." />
                <p className="break-all text-[16px] font-semibold">{modelName}</p>
                {modelPath && <p className="mt-1 break-all font-mono text-[12px] text-ink-3 select-text">{modelPath}</p>}
                {engine && <p className="mt-3 text-[13px] text-ink-2">Runs on <b>{engine}</b></p>}
                {engine?.includes("slow mode") && <p className="mt-1 text-[13px] text-ink-2">Close big apps and restart Juno to get full speed.</p>}
                <button type="button" onClick={onPickModel} disabled={switchingModel || streaming} className="btn mt-5">
                  {switchingModel ? "Loading model" : modelPath ? "Change model" : "Choose model file"}
                </button>
              </>
            )}

            {category === "agent" && (agent
              ? <AgentSettings agent={agent} onChanged={onAgentChanged} />
              : <Heading title="Agent" about="Waiting for Juno's engine to start." />)}

            {category === "memory" && (
              <>
                <Heading title="Memory" about="What the agent knows about you, and steps that worked before. It uses them in tasks and in the Voice tab. Chat knows the facts too." />
                {open && agent && <MemorySettings saving={agent.memory.saving} onChanged={onAgentChanged} />}
              </>
            )}

            {category === "voice" && (
              <>
                <Heading title="Voice" about="How Juno sounds, and how you call it." />
                {open && <VoiceSettings controls={voice} />}
              </>
            )}

            {category === "background" && (
              <>
                <Heading title="Background" about="What Juno does when its window is closed." />
                {open && <BackgroundSettings />}
              </>
            )}

            {category === "away" && (
              <>
                <Heading title="Away" about="Talk to Juno and run tasks from your phone or another computer. It only works on your own devices, over your private Tailscale network." />
                {open && <AwaySettings />}
              </>
            )}

            {category === "look" && (
              <>
                <Heading title="Look" about="Juno in daylight, or on the night side." />
                <div role="radiogroup" aria-label="Look" className="inline-flex border border-ink">
                  {(Object.keys(THEMES) as Theme[]).map((t) => (
                    <button key={t} type="button" role="radio" aria-checked={theme === t} onClick={() => onTheme(t)}
                      className={`h-9 px-4 text-[13px] font-medium transition-colors ${theme === t ? "bg-ink text-sheet" : "hover:bg-shade"}`}>
                      {THEMES[t]}
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
