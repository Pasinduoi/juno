import type { CSSProperties } from "react";
import { LEVELS, type AgentState, type Run } from "../lib/agent";
import type { Talk } from "../lib/voice";
import { ApprovalCard } from "./agent/ApprovalCard";
import { MicGlyph } from "./Glyphs";
import { Markdown } from "./Markdown";
import { doing } from "./agent/RunView";

interface Props {
  talk: Talk;
  /** How loud the mic hears you, 0 to 1. */
  level: number;
  converse: (order: "tap" | "stop" | "end" | "fresh") => void;
  run: Run | null;
  agent: AgentState | null;
  ready: boolean;
  installed?: boolean;
  onSteps: (run: string) => void;
  refresh: () => void;
}

const TITLES: Record<Talk["phase"], string> = {
  off: "Press the mic and talk", starting: "One moment", listening: "I'm listening", writing: "Writing down what you said",
  working: "Working on it", speaking: "Juno is talking",
};
const HINTS: Record<Talk["phase"], string> = {
  off: "Ask something, or tell Juno what to do on your PC. It answers out loud, then listens again.",
  starting: "", listening: "Pause when you're done, or press the mic.", writing: "",
  working: "Press the mic to add something.", speaking: "Press the mic to interrupt.",
};

/** Talking with the agent out loud: one big mic, and what is being said. */
export function VoiceView({ talk, level, converse, run, agent, ready, installed, onSteps, refresh }: Props) {
  const { phase } = talk;
  const on = phase !== "off";
  const queued = phase === "working" && run?.status === "queued";
  const step = run?.steps.at(-1);
  const asking = run !== null && run.approvals.length > 0;
  const now = queued ? "Waiting for the agent to finish another task."
    : phase === "working" && step?.kind === "tool" ? doing(step) : HINTS[phase];
  // Only this turn: what Juno has said since you last spoke.
  const steps = run?.steps ?? [];
  const last = steps.findLastIndex((s) => s.kind === "user");
  const answer = steps.slice(last + 1).filter((s) => s.kind === "text" && s.text?.trim()).at(-1)?.text;

  if (installed === false) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center px-6 text-center">
        <h2 className="font-serif text-[34px] leading-tight">Voice isn't installed</h2>
        <p className="mt-2 max-w-md text-[14px] text-ink-2">The steps are in CLAUDE.md, in Juno's project folder, under "Voice".</p>
      </div>
    );
  }

  return (
    <div className="relative min-h-0 flex-1 overflow-y-auto">
      <div className="flex min-h-full flex-col items-center justify-center px-6 py-8 text-center">
        <div className={`talk-mic shrink-0 ${asking ? "-my-10 scale-[.6]" : ""}`} style={{ "--level": phase === "listening" ? level : 0 } as CSSProperties}>
          {phase === "listening" && [1, 2, 3].map((n) => <span key={n} aria-hidden className="talk-ring" style={{ "--n": n } as CSSProperties} />)}
          {phase !== "listening" && <span aria-hidden className="talk-orbit" data-on={phase === "working" || phase === "writing" || phase === "starting" || undefined} />}
          <button type="button" onClick={() => converse("tap")} disabled={!ready && !on} data-on={phase === "listening" || undefined} className="talk-button"
            aria-label={phase === "off" ? "Start talking" : phase === "listening" ? "Finish speaking" : "Interrupt and talk"}>
            {phase === "speaking"
              ? <span aria-hidden className="voice-level talk-voice" style={{ height: 52, gap: 6 }}><i /><i /><i /><i /><i /></span>
              : <MicGlyph size={58} />}
          </button>
        </div>

        <div role="status">
          <h2 className="font-serif text-[34px] leading-tight">{asking && phase !== "listening" ? "I need your OK" : TITLES[phase]}</h2>
          <p className="mx-auto mt-1 min-h-[21px] max-w-md truncate whitespace-normal text-[14px] text-ink-2">{!ready && !on ? "The model is still loading." : now}</p>
          {talk.note && <p className="rise mt-2 text-[14px] font-semibold text-red-deep">{talk.note}</p>}
        </div>

        {asking && (
          <div className="mt-5 flex w-full max-w-2xl flex-col gap-4 text-left">{run.approvals.map((a) => <ApprovalCard key={a.id} approval={a} onAnswered={refresh} />)}</div>
        )}

        {on && (
          <div className="mt-5 flex gap-2">
            <button type="button" onClick={() => converse("end")} className="btn">End conversation</button>
            {(phase === "working" || phase === "speaking") && <button type="button" onClick={() => converse("stop")} className="btn btn-line">Stop this</button>}
          </div>
        )}

        {talk.heard && (
          <section aria-label="Conversation" className="mt-8 w-full max-w-2xl border-t border-rule pt-5 text-left">
            <p className="ml-auto w-fit max-w-[85%] bg-slab px-4 py-2 text-[15px] text-on-slab select-text">{talk.heard}</p>
            {answer && <div className="mt-4 select-text"><Markdown text={answer} /></div>}
            <p className="mt-5 flex gap-5 text-[13px]">
              {talk.run && <button type="button" onClick={() => onSteps(talk.run)} className="text-ink-2 underline underline-offset-4 hover:text-red">See every step</button>}
              <button type="button" onClick={() => converse("fresh")} className="text-ink-2 underline underline-offset-4 hover:text-red">Start a new conversation</button>
            </p>
          </section>
        )}

        {agent && <p className="note mt-8">Permission: {LEVELS[agent.settings.level].name}. Change it in Settings.</p>}
      </div>
    </div>
  );
}
