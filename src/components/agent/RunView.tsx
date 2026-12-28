import { useRef, useState, type FormEvent } from "react";
import { useStickToBottom } from "../../hooks/useStickToBottom";
import { formatWhen, isLive, LEVELS, type Run, type Step } from "../../lib/agent";
import { api } from "../../lib/api";
import { Markdown } from "../Markdown";
import { TrashGlyph } from "../Glyphs";
import { LatestButton } from "../LatestButton";
import { QuoteButton, Quoted, QuoteStrip } from "../Quote";
import { ApprovalCard } from "./ApprovalCard";
import { ChangedFiles } from "./ChangedFiles";
import { StatusMark, statusName } from "./StatusMark";

const VERBS: Record<string, string> = {
  read: "Read", write: "Wrote", edit: "Edited", powershell: "Ran command", web_search: "Searched the web",
  web_fetch: "Opened page", list_files: "Looked in", find_files: "Searched files", move_file: "Moved", trash_file: "Recycled",
  see_window: "Looked at", open_app: "Opened app", click: "Clicked", type_text: "Typed", fill_form: "Filled in", press_keys: "Pressed keys", scroll: "Scrolled", memory: "Used memory",
};
const DOING: Record<string, string> = {
  read: "Reading", write: "Writing", edit: "Editing", powershell: "Running command", web_search: "Searching the web",
  web_fetch: "Opening page", list_files: "Looking in", find_files: "Searching files", move_file: "Moving", trash_file: "Recycling",
  see_window: "Looking at", open_app: "Opening app", click: "Clicking", type_text: "Typing", fill_form: "Filling in", press_keys: "Pressing keys", scroll: "Scrolling", memory: "Using memory",
};

function label(step: Step): string {
  const tool = step.tool ?? "";
  if (step.status === "running") return DOING[tool] ?? tool;
  if (step.status === "blocked") return `Not allowed: ${(DOING[tool] ?? tool).toLowerCase()}`;
  if (step.status === "failed") return `Failed: ${(DOING[tool] ?? tool).toLowerCase()}`;
  return VERBS[tool] ?? tool;
}

/** What a step is doing, in one line. */
export const doing = (step: Step) => [label(step), step.target?.split("\n")[0].slice(0, 80)].filter(Boolean).join(": ");

/** One point on the task's path. Filled means done, red means happening or refused. */
function ToolStep({ step }: { step: Step }) {
  const mark = { running: "bg-red border-red", done: "bg-ink border-ink", failed: "bg-paper border-red", blocked: "bg-paper border-red" }[step.status ?? "done"];
  return (
    <li className="rise relative pl-8">
      <span className={`absolute left-[5px] top-[7px] h-[9px] w-[9px] rounded-full border-[1.5px] ${mark}`} />
      <details className="group">
        <summary className="flex cursor-pointer list-none items-baseline gap-2 py-0.5 text-[14px] hover:text-red">
          <span className="shrink-0 font-semibold">{label(step)}</span>
          <span className="min-w-0 truncate font-mono text-[12px] text-ink-3 group-open:whitespace-pre-wrap group-open:break-all">{step.target}</span>
        </summary>
        {step.output?.trim() && (
          <pre className="mb-2 mt-1 max-h-72 overflow-auto whitespace-pre-wrap break-words border-l border-rule bg-sheet px-3 py-2 font-mono text-[12px] leading-relaxed text-ink-2 select-text">{step.output.trim()}</pre>
        )}
      </details>
    </li>
  );
}

interface Props { run: Run; onChanged: () => void; onDeleted: () => void }

export function RunView({ run, onChanged, onDeleted }: Props) {
  const [reply, setReply] = useState("");
  const [quote, setQuote] = useState({ run: "", text: "" });
  const quoted = quote.run === run.id ? quote.text : "";
  const replyBox = useRef<HTMLInputElement>(null);
  const [error, setError] = useState("");
  const live = isLive(run.status);
  const { box, content, away, jump } = useStickToBottom<HTMLDivElement>(run.id);

  const act = async (call: Promise<unknown>, then = onChanged) => {
    setError("");
    try { await call; then(); } catch (e) { setError(e instanceof Error ? e.message : "That didn't work. Try again."); }
  };
  const send = (e: FormEvent) => {
    e.preventDefault();
    if (!reply.trim()) return;
    jump();
    void act(api(`/agent/runs/${run.id}/reply`, "POST", { text: reply, quote: quoted }), () => { setReply(""); setQuote({ run: "", text: "" }); onChanged(); });
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="relative flex min-h-0 flex-1 flex-col">
      <div ref={box} className="min-h-0 flex-1 overflow-y-auto">
        <div ref={content} className="mx-auto max-w-3xl px-6 py-8">
          <header className="flex items-start gap-4 border-b border-ink pb-5">
            <div className="min-w-0 flex-1">
              <p className="flex items-center gap-2 text-[13px] font-semibold"><StatusMark status={run.status} />{statusName[run.status]}</p>
              <h2 className="mt-2 max-h-40 overflow-y-auto whitespace-pre-wrap pb-1 font-serif text-[28px] leading-[1.2] select-text">{run.task}</h2>
              <p className="note mt-3">
                {LEVELS[run.level].name} · {run.folders.map((f) => f.split(/[\\/]/).pop()).join(", ")} · {formatWhen(run.started ?? run.created)}
                {run.finished && run.started ? ` · took ${Math.max(1, Math.round((run.finished - run.started) / 60))} min` : ""}
              </p>
              {run.files && (
                <p className="note mt-1 break-words" title={run.files.join("\n")}>
                  With {run.files.slice(0, 6).map((f) => f.split(/[\\/]/).pop()).join(", ")}{run.files.length > 6 ? ` and ${run.files.length - 6} more` : ""}
                </p>
              )}
            </div>
            {live
              ? <button type="button" onClick={() => act(api(`/agent/runs/${run.id}/stop`, "POST"))} className="btn btn-line shrink-0">Stop</button>
              : <button type="button" aria-label="Delete this task and its log" title={run.changed.some((c) => !c.undone) ? "Delete this task. Its file changes can still be undone for 30 days, in Settings, Agent" : "Delete this task and its log"} onClick={() => act(api(`/agent/runs/${run.id}`, "DELETE"), onDeleted)} className="icon-btn"><TrashGlyph /></button>}
          </header>

          <ol className="relative mt-6 flex flex-col gap-3">
            {run.steps.length > 0 && <span aria-hidden className="absolute bottom-2 left-[9px] top-2 w-px bg-rule" />}
            {run.steps.map((step) =>
              step.kind === "tool" ? <ToolStep key={step.id} step={step} />
              : step.kind === "user" ? <li key={step.id} className="rise relative ml-8 self-start bg-slab px-4 py-2 text-[14px] text-on-slab select-text">{step.quote && <Quoted text={step.quote} />}{step.text}</li>
              : step.kind === "note" ? <li key={step.id} className="note relative pl-8">{step.text}</li>
              : <li key={step.id} className="relative bg-paper py-1 pl-8"><div data-quotable><Markdown text={step.text ?? ""} /></div></li>
            )}
            {run.status === "running" && <li className="relative flex items-center gap-3 bg-paper text-[13px] text-ink-3"><span className="orbiter ml-[1px]"><i /></span>Working</li>}
            {run.status === "queued" && <li className="note pl-8">Waiting for its turn.</li>}
          </ol>

          {run.error && <p className="mt-5 border-l-2 border-red pl-4 text-[14px] text-red-deep">{run.error}</p>}
          <div className="mt-6 flex flex-col gap-4">
            {run.approvals.map((a) => <ApprovalCard key={a.id} approval={a} onAnswered={onChanged} />)}
          </div>
          {!live && run.changed.length > 0 && <ChangedFiles run={run} act={act} />}
        </div>
      </div>
      {run.status !== "queued" && <QuoteButton onQuote={(text) => { setQuote({ run: run.id, text }); replyBox.current?.focus(); }} />}
      <LatestButton shown={away} onClick={jump} />
      </div>

      <form onSubmit={send} className="border-t border-rule px-6 py-4">
        {error && <p role="alert" className="mx-auto mb-2 max-w-3xl text-[13px] text-red-deep">{error}</p>}
        {quoted && <div className="mx-auto max-w-3xl"><QuoteStrip text={quoted} onRemove={() => setQuote({ run: "", text: "" })} /></div>}
        <div className="mx-auto flex max-w-3xl gap-2">
          <input ref={replyBox} value={reply} onChange={(e) => setReply(e.target.value)} disabled={run.status === "queued"} aria-label="Message to the agent"
            placeholder={live ? "Add something while it works" : "Ask a follow-up or say what to do next"} className="field h-11 min-w-0 flex-1 px-4 text-[15px]" />
          <button type="submit" disabled={!reply.trim()} className="btn min-h-11">Send</button>
        </div>
      </form>
    </div>
  );
}
