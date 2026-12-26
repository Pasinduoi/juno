import type { Talk } from "../lib/voice";
import { MicGlyph } from "./Glyphs";

interface Props { phase: Talk["phase"]; onPress: () => void; disabled?: boolean }

/** The big mic. It keeps still: red means that it's listening, bars that Juno is talking. */
export function JunoOrb({ phase, onPress, disabled }: Props) {
  return (
    <span className="talk-mic shrink-0" data-phase={phase}>
      <span aria-hidden className="talk-orbit" />
      <button type="button" onClick={onPress} disabled={disabled} className="talk-button"
        aria-label={phase === "off" ? "Start talking" : phase === "listening" ? "Finish speaking" : "Interrupt and talk"}>
        {phase === "speaking"
          ? <span aria-hidden className="talk-voice"><i /><i /><i /><i /><i /></span>
          : <MicGlyph size={58} />}
      </button>
    </span>
  );
}
