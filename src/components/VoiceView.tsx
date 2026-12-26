import { useEffect, useState } from "react";
import { LEVELS, type AgentState, type Run } from "../lib/agent";
import { api } from "../lib/api";
import type { Mood, Talk } from "../lib/voice";
import { ApprovalCard } from "./agent/ApprovalCard";
import { JunoOrb } from "./JunoOrb";
import { Markdown } from "./Markdown";
import { doing } from "./agent/RunView";

interface Props {
  talk: Talk;
  /** How loud you are, or Juno while it talks. 0 to 1. */
  level: number;
  mood: Mood;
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

const FLOW_HINTS: Partial<typeof HINTS> = {
  working: "Just talk to add something.", speaking: "Talk over Juno whenever you like.",
};

interface Switches { flow: boolean; wake: boolean }

/** The switches for talking over Juno and for calling it by name. */
function useSwitches() {
  const [on, setOn] = useState<Switches>({ flow: false, wake: false });
  const [error, setError] = useState("");
  useEffect(() => { api<Switches>("/voice/settings").then((s) => setOn({ flow: s.flow, wake: s.wake }), () => {}); }, []);
  const change = (name: keyof Switches, next: boolean) => {
    setOn((s) => ({ ...s, [name]: next }));
    setError("");
    api("/voice/settings", "PUT", { [name]: next }).catch((e) => {
      setOn((s) => ({ ...s, [name]: !next }));
      setError(e instanceof Error ? e.message : "Couldn't save. Try again.");
    });
  };
  return { on, change, error };
}

function Switch({ title, about, on, onChange }: { title: string; about: string; on: boolean; onChange: (next: boolean) => void }) {
  return (
    <label className="flex cursor-pointer items-center gap-3 text-[14px]">
      <input type="checkbox" role="switch" checked={on} onChange={(e) => onChange(e.target.checked)} className="switch" />
      <span><b>{title}</b><br /><span className="text-ink-2">{about}</span></span>
    </label>
  );
}

/** Talking with the agent out loud: one big mic, and what is being said. */
export function VoiceView({ talk, level, mood, converse, run, agent, ready, installed, onSteps, refresh }: Props) {
  const { phase } = talk;
  const { on: { flow, wake }, change, error: switchError } = useSwitches();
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

  return (
    <div className="relative min-h-0 flex-1 overflow-y-auto">
      <div className="flex min-h-full flex-col items-center justify-center px-6 py-8 text-center">
        <div className={asking ? "-my-10 scale-[.6]" : ""}>
          <JunoOrb phase={phase} mood={mood} level={level} onPress={() => converse("tap")} disabled={!ready && !on} />
        </div>

        <div role="status">
          <h2 className="font-serif text-[34px] leading-tight">{asking && phase !== "listening" ? "I need your OK" : wake && !on ? "Say “Juno”, or press the mic" : TITLES[phase]}</h2>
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

        <div className="mt-8 flex w-full max-w-md flex-col gap-4 text-left">
          <Switch title="Say “Juno” to start" on={wake} onChange={(next) => change("wake", next)}
            about={wake ? "The mic is always on while Juno is open. Only what follows the name is used, and nothing is saved." : "Call Juno by name, from any app."} />
          <Switch title="Free flow" on={flow} onChange={(next) => change("flow", next)}
            about={flow ? "The mic stays on during a conversation, so you can talk over Juno. Works best with headphones." : "Talk over Juno while it works or answers."} />
        </div>
        {switchError && <p role="alert" className="mt-2 text-[14px] text-red-deep">{switchError}</p>}

        {agent && <p className="note mt-6">Permission: {LEVELS[agent.settings.level].name}. Change it in Settings.</p>}
      </div>
    </div>
  );
}
