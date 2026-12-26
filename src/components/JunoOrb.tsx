import type { CSSProperties } from "react";
import type { Mood, Talk } from "../lib/voice";
import { MicGlyph } from "./Glyphs";

interface Props {
  phase: Talk["phase"];
  mood: Mood;
  /** How loud you are while Juno listens, or Juno while it talks. 0 to 1. */
  level: number;
  onPress: () => void;
  disabled?: boolean;
}

/** The big mic. It moves with your voice, and with Juno's voice and mood. */
export function JunoOrb({ phase, mood, level, onPress, disabled }: Props) {
  const busy = phase === "working" || phase === "writing" || phase === "starting";
  const sounding = phase === "listening" || phase === "speaking";
  return (
    <span className="talk-mic shrink-0" data-phase={phase} data-mood={mood} style={{ "--level": sounding ? level : 0 } as CSSProperties}>
      {sounding && [1, 2, 3].map((n) => <span key={n} aria-hidden className="talk-ring" style={{ "--n": n } as CSSProperties} />)}
      {!sounding && <span aria-hidden className="talk-orbit" data-on={busy || undefined} />}
      <button type="button" onClick={onPress} disabled={disabled} className="talk-button"
        aria-label={phase === "off" ? "Start talking" : phase === "listening" ? "Finish speaking" : "Interrupt and talk"}>
        {phase === "speaking"
          ? <span aria-hidden className="talk-voice"><i /><i /><i /><i /><i /></span>
          : <MicGlyph size={58} />}
      </button>
    </span>
  );
}
