import { useState, type CSSProperties } from "react";
import { isLive, type RunSummary } from "../../lib/agent";
import { Mascot } from "../Mascot";
import { statusName } from "./StatusMark";

const MOST = 8;
const FILLER = new Set(("a an the my your me i you it to of for in on at and then please can could would will just with from into " +
  "this that some hey juno").split(" "));

/** The first words that say what a task is about, short enough for a small circle. */
function shortName(task: string): string[] {
  const words = task.split(/\s+/).map((w) => w.replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "")).filter(Boolean);
  const telling = words.filter((w) => !FILLER.has(w.toLowerCase()) && !/^\d+$/.test(w));
  const picked = (telling.length ? telling : words).slice(0, 3);
  return picked.map((w, i) => (i ? w : w[0].toUpperCase() + w.slice(1)));
}

const LOOK: Record<string, string> = {
  running: "border-ink bg-ink text-paper",
  waiting: "border-red bg-red text-sheet",
  queued: "border-dashed border-ink-3 bg-paper text-ink-2",
};

/** Every task the agent is handling circles Juno. Pick one to open it. */
export function TaskOrbit({ runs, onOpen }: { runs: RunSummary[]; onOpen: (id: string) => void }) {
  const [pointed, setPointed] = useState<string | null>(null);
  const live = runs.filter((r) => isLive(r.status)).sort((a, b) => a.created - b.created);
  const shown = live.slice(0, MOST);
  const running = live.find((r) => r.status === "running");
  const waiting = live.filter((r) => r.status === "waiting");
  const focus = live.find((r) => r.id === pointed);

  const mood = waiting.length ? "alert" : running ? "generating" : live.length ? "typing" : "sleeping";
  const title = focus ? statusName[focus.status]
    : waiting.length ? `${waiting.length} ${waiting.length === 1 ? "needs" : "need"} your OK`
    : running ? "Working" : live.length ? "In line" : "Nothing in orbit";
  const detail = focus ? focus.task : waiting.length ? waiting[0].task : running ? running.last || "Starting" : live.length ? "" : "Tasks you start will circle here";

  return (
    <div className="task-orbit" role="group" aria-label="Tasks the agent is handling">
      <svg className="absolute inset-0 h-full w-full" aria-hidden><circle className="task-ring" cx="50%" cy="50%" /></svg>
      <div className="task-core">
        <Mascot state={mood} title={title} size={44} />
        <p className="mt-2 text-[13px] font-semibold leading-tight">{title}</p>
        {detail && <p className="mt-0.5 line-clamp-2 break-words text-[12px] leading-snug text-ink-2">{detail}</p>}
      </div>
      {shown.map((run, i) => (
        <button key={run.id} type="button" onClick={() => onOpen(run.id)} className="task-moon"
          style={{ "--at": `${(i / shown.length) * 360}deg` } as CSSProperties}
          aria-label={`${statusName[run.status]}: ${run.task.slice(0, 120)}`}
          onPointerEnter={() => setPointed(run.id)} onPointerLeave={() => setPointed(null)}
          onFocus={() => setPointed(run.id)} onBlur={() => setPointed(null)}>
          <span className={`stamp task-disc ${LOOK[run.status]}`}>
            {shortName(run.task).map((word, n) => <span key={n} className="max-w-full truncate">{word}</span>)}
          </span>
        </button>
      ))}
      {live.length > MOST && <p className="note absolute bottom-0 right-0">+{live.length - MOST} more in line</p>}
    </div>
  );
}
