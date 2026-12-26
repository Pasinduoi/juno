import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { VOICE_SAVED, type VoiceControls } from "../lib/voice";
import { KeyInput } from "./KeyInput";
import { Switch } from "./Switch";

interface Choices { voice: string; speed: number; updates: boolean; wake: boolean; talk_key: string; stop_key: string }
interface Saved extends Choices { voices: string[]; keys_taken: string[] }

const SAMPLE = "Hi, I'm Juno. Tell me what you need, and I'll get on with it.";

/** Which voice reads aloud, and how. Every change is saved at once. */
export function VoiceSettings({ controls }: { controls: VoiceControls }) {
  const [saved, setSaved] = useState<Saved | null>(null);
  const [error, setError] = useState("");
  const saving = useRef(Promise.resolve());

  useEffect(() => {
    api<Saved>("/voice/settings").then(setSaved, () => setError("Voice settings couldn't be loaded. Close Settings and try again."));
  }, []);

  if (!saved) return <p className="text-[14px] text-ink-2">{error || "Loading"}</p>;
  if (!saved.voices.length) return <p className="max-w-[60ch] text-[14px] text-ink-2">Voice isn't installed. The steps are in CLAUDE.md, in Juno's project folder, under "Voice".</p>;

  const change = (part: Partial<Choices>) => {
    const before = saved;
    setSaved({ ...saved, ...part });
    setError("");
    // One after another, so a slower earlier save can't undo a later one.
    saving.current = saving.current.then(() => api<Saved>("/voice/settings", "PUT", part))
      .then((now) => { setSaved((s) => s && { ...s, keys_taken: now.keys_taken }); window.dispatchEvent(new Event(VOICE_SAVED)); }, (e) => { setSaved(before); setError(e instanceof Error ? e.message : "Couldn't save. Try again."); });
  };
  const busy = controls.talk.phase !== "off" || !["off", "speaking"].includes(controls.state);
  const hear = async () => {
    await saving.current;
    controls.say(SAMPLE);
    controls.sayEnd();
  };
  const groups = [["Female", "F"], ["Male", "M"]].map(([label, first]) => ({ label, voices: saved.voices.filter((v) => v.startsWith(first)) }));

  return (
    <>
      <div role="radiogroup" aria-label="Voice" className="flex flex-col gap-3">
        {groups.filter((g) => g.voices.length).map((g) => (
          <div key={g.label} className="flex items-center gap-4">
            <span className="w-14 text-[14px] font-bold">{g.label}</span>
            <div className="inline-flex border border-ink">
              {g.voices.map((v) => (
                <button key={v} type="button" role="radio" aria-checked={saved.voice === v} aria-label={`${g.label} ${v.slice(1)}`} onClick={() => change({ voice: v })}
                  className={`h-9 min-w-11 px-3 text-[13px] font-medium transition-colors ${saved.voice === v ? "bg-ink text-sheet" : "hover:bg-shade"}`}>
                  {v.slice(1)}
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>

      <label className="mt-7 block text-[14px] font-bold">
        Speed
        <span className="mt-2 flex items-center gap-4 font-normal">
          <input type="range" min={0.8} max={1.4} step={0.05} value={saved.speed} className="w-56 accent-red"
            onChange={(e) => setSaved({ ...saved, speed: Number(e.target.value) })}
            onPointerUp={(e) => change({ speed: Number(e.currentTarget.value) })} onKeyUp={(e) => change({ speed: Number(e.currentTarget.value) })} />
          <span className="text-[14px] tabular-nums text-ink-2">{saved.speed.toFixed(2)}×</span>
        </span>
      </label>

      <button type="button" onClick={hear} disabled={busy} className="btn mt-7">{controls.state === "speaking" ? "Hear it again" : "Hear it"}</button>
      {busy && <p className="mt-2 text-[13px] text-ink-2">End the conversation first.</p>}

      <div className="mt-9">
        <Switch title="Say “Juno” to start" on={saved.wake} onChange={(wake) => change({ wake })}
          about={saved.wake ? "The mic is always on while Juno is open. Only what follows the name is used, and nothing is saved." : "Call Juno by name, from any app."} />
      </div>

      <h4 className="mt-9 text-[14px] font-bold">Hotkeys</h4>
      <p className="mb-3 mt-1 text-[14px] text-ink-2">They work in every app while Juno is open. Stop makes Juno quiet, turns the mic off and stops what it's doing.</p>
      <div className="flex flex-col gap-2">
        <KeyInput label="Talk" value={saved.talk_key} taken={saved.keys_taken.includes("talk_key")} onChange={(talk_key) => change({ talk_key })} />
        <KeyInput label="Stop" value={saved.stop_key} taken={saved.keys_taken.includes("stop_key")} onChange={(stop_key) => change({ stop_key })} />
      </div>

      <label className="mt-7 flex items-start gap-3 text-[14px]">
        <input type="checkbox" checked={saved.updates} onChange={(e) => change({ updates: e.target.checked })} className="mt-1 size-4 accent-red" />
        <span><b>Speak up about tasks</b><br />Reads out the result of a task that took over a minute, and says when one needs your OK.</span>
      </label>
      {(error || controls.note) && <p role="alert" className="mt-4 text-[14px] text-red-deep">{error || controls.note}</p>}
    </>
  );
}
