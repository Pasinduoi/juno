import { useEffect, useState } from "react";
import { LEVELS, type AgentState, type Run } from "../lib/agent";
import { api } from "../lib/api";
import { VOICE_SAVED, type Talk } from "../lib/voice";
import { ApprovalCard } from "./agent/ApprovalCard";
import { MicGlyph } from "./Glyphs";
import { Markdown } from "./Markdown";
import { RingChart } from "./RingChart";
import { Switch } from "./Switch";
import { doing } from "./agent/steps";

interface Props {
  talk: Talk;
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
  working: "Press the mic to add something.", speaking: "Say “Juno, stop” to end it, or press the mic.",
};

const FLOW_HINTS: Partial<typeof HINTS> = {
  working: "Just talk to add something.", speaking: "Talk over Juno whenever you like.",
};

/** Free flow, and whether Juno listens for its name (that switch is in Settings). */
function useSwitches() {
  const [on, setOn] = useState({ flow: false, wake: false });
  const [error, setError] = useState("");
  useEffect(() => {
    const load = () => void api<typeof on>("/voice/settings").then((s) => setOn({ flow: s.flow, wake: s.wake }), () => {});
    load();
    window.addEventListener(VOICE_SAVED, load);
    return () => window.removeEventListener(VOICE_SAVED, load);
  }, []);
  const setFlow = (flow: boolean) => {
    setOn((s) => ({ ...s, flow }));
    setError("");
    api("/voice/settings", "PUT", { flow }).catch((e) => {
      setOn((s) => ({ ...s, flow: !flow }));
      setError(e instanceof Error ? e.message : "Couldn't save. Try again.");
    });
  };
  return { on, setFlow, error };
}

/** Talking with the agent out loud: Saturn's rings show the sound, above what is being said. */
export function VoiceView({ talk, converse, run, agent, ready, installed, onSteps, refresh }: Props) {
  const { phase } = talk;
  const { on: { flow, wake }, setFlow, error: switchError } = useSwitches();
  const on = phase !== "off";
  const queued = phase === "working" && run?.status === "queued";
  const step = run?.steps.at(-1);
  const asking = run !== null && run.approvals.length > 0;
  const now = queued ? "Waiting for the agent to finish another task."
    : phase === "working" && step?.kind === "tool" ? doing(step) : (flow && FLOW_HINTS[phase]) || HINTS[phase];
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

  const far = talk.far === true && on;
  const title = asking && phase !== "listening" ? "I need your OK" : wake && !on ? "Say “Juno”, or press the mic" : TITLES[phase];
  // Words need room below, so Saturn moves up and gets smaller.
  const words = asking || talk.heard !== "";
  const locked = !ready && !on;

  return (
    <div className="relative flex min-h-0 flex-1 flex-col overflow-hidden">
      <div className="absolute inset-0 overflow-hidden">
        <div data-words={words || undefined} className="ring-place absolute left-1/2">
          <RingChart phase={phase} />
          <button type="button" tabIndex={-1} aria-hidden onClick={() => converse("tap")} disabled={locked} className="absolute left-[-130px] top-[-130px] size-[260px] rounded-full" />
        </div>
        <div className="grain" />
      </div>

      {words && <div className="h-[40%] shrink-0" />}
      <div className="pointer-events-none relative flex min-h-0 flex-1 flex-col overflow-y-auto">
        <div className={`pointer-events-auto mx-auto w-full px-6 pb-8 text-center ${words ? "max-w-[688px] pt-3" : "mt-auto max-w-[900px]"}`}>
          <div role="status">
            <h2 className={`font-serif leading-[.98] ${words ? "text-[40px]" : "text-[60px] max-lg:text-[48px]"}`}>{title}</h2>
            <p className="mx-auto mt-3 min-h-[21px] max-w-md text-[14px] text-ink-2">{locked ? "The model is still loading." : far ? "You are talking on another device. Press the mic to go on here." : now}</p>
            {talk.note && <p className="rise mx-auto mt-2 max-w-md text-[14px] font-semibold text-red-deep">{talk.note}</p>}
          </div>

          {asking && (
            <div className="mt-5 flex flex-col gap-4 text-left">{run.approvals.map((a) => <ApprovalCard key={a.id} approval={a} onAnswered={refresh} />)}</div>
          )}

          {talk.heard && (
            <section aria-label="Conversation" className="mt-6 border-t border-rule pt-5">
              <p className="mx-auto w-fit max-w-full bg-slab px-4 py-2 text-[15px] text-on-slab select-text">{talk.heard}</p>
              {answer && <div className="mt-4 text-left select-text"><Markdown text={answer} /></div>}
              <p className="mt-5 flex justify-center gap-5 text-[13px]">
                {talk.run && <button type="button" onClick={() => onSteps(talk.run)} className="text-ink-2 underline underline-offset-4 hover:text-red">See every step</button>}
                <button type="button" onClick={() => converse("fresh")} className="text-ink-2 underline underline-offset-4 hover:text-red">Start a new conversation</button>
              </p>
            </section>
          )}
        </div>
      </div>

      <div className="relative z-10 px-6 pb-5 pt-2 max-md:px-3">
        {switchError && <p role="alert" className="mx-auto mb-2 max-w-3xl text-[14px] text-red-deep">{switchError}</p>}
        <div className="mx-auto flex max-w-3xl flex-wrap items-center gap-x-5 gap-y-2 border border-ink-3 bg-sheet p-2">
          <button type="button" onClick={() => converse("tap")} disabled={locked} data-live={phase === "listening" || undefined} className="talk-key"
            aria-label={phase === "off" ? "Start talking" : phase === "listening" ? "Finish speaking" : "Interrupt and talk"}><MicGlyph size={26} /></button>
          <div className="min-w-0 flex-1">
            <Switch title="Free flow" on={flow} onChange={setFlow} about={flow ? "Talk over Juno any time. Best with headphones." : "Talk over Juno while it works or answers."} />
          </div>
          {on ? (
            <div className="flex gap-2">
              {(phase === "working" || phase === "speaking") && <button type="button" onClick={() => converse("stop")} className="btn btn-line">Stop this</button>}
              <button type="button" onClick={() => converse("end")} className="btn">End conversation</button>
            </div>
          ) : agent && <p className="note pr-2 text-right max-md:hidden">{LEVELS[agent.settings.level].name}<br />Change it in Settings</p>}
        </div>
      </div>
    </div>
  );
}
