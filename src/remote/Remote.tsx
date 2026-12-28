import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Markdown } from "../components/Markdown";
import { RingChart } from "../components/RingChart";
import { doing } from "../components/agent/steps";
import { useLine, type FarRun } from "./line";
import { pair, signIn } from "./passkey";

const TITLES = {
  off: "Tap Saturn and talk", starting: "One moment", listening: "I'm listening", writing: "Got it",
  working: "Working on it", speaking: "Juno is talking",
};
const thisDevice = () => (/iPhone|iPad|Android|Windows|Mac/.exec(navigator.userAgent)?.[0] ?? "Device").replace("Mac", "Mac computer").replace("Windows", "Windows computer");

const said = (e: unknown) => e instanceof DOMException ? "That was cancelled. Try again." : e instanceof Error ? e.message : "That didn't work. Try again.";

/** Before anything else: this device's passkey, or a pairing code from the PC. */
function Door({ onIn }: { onIn: (token: string) => void }) {
  const [code, setCode] = useState(() => decodeURIComponent(location.hash.slice(1)).slice(0, 12));
  const [pairing, setPairing] = useState(code !== "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { if (location.hash) history.replaceState(null, "", "/"); }, []);

  const go = async (e?: FormEvent) => {
    e?.preventDefault();
    setBusy(true); setError("");
    try { onIn(pairing ? await pair(code, thisDevice()) : await signIn()); } catch (x) { setError(said(x)); setBusy(false); }
  };
  return (
    <main className="far">
      <div className="far-space"><div className="far-planet"><RingChart phase="off" /></div><div className="grain" /></div>
      <form onSubmit={go} className="relative mx-auto flex w-full max-w-md flex-col gap-4 px-6 pt-[12dvh] text-center">
        <h1 className="font-serif text-[56px] leading-none">Juno</h1>
        {pairing ? (
          <>
            <p className="text-[15px] text-ink-2">On your PC, open Juno, then Settings, Away, and choose Add a device.</p>
            <input value={code} onChange={(e) => setCode(e.target.value)} aria-label="Pairing code" placeholder="Pairing code" autoComplete="off" autoCapitalize="characters" spellCheck={false}
              className="field h-12 px-4 text-center font-mono uppercase tracking-[.2em]" />
          </>
        ) : <p className="text-[15px] text-ink-2">Your PC, from anywhere. Only on your own devices.</p>}
        <button type="submit" disabled={busy || (pairing && !code.trim())} className="btn h-12 justify-center text-[16px]">{busy ? "One moment" : pairing ? "Pair this device" : "Unlock"}</button>
        {error && <p role="alert" className="text-[14px] font-semibold text-red-deep">{error}</p>}
        <button type="button" onClick={() => { setPairing(!pairing); setError(""); }} className="py-2 text-[14px] text-ink-2 underline underline-offset-4">{pairing ? "This device is already paired" : "Pair a new device"}</button>
      </form>
    </main>
  );
}

const ASKS: Record<string, string> = { powershell: "Run this command?", send: "Send this?", trash_file: "Move this to the Recycle Bin?", write: "Write this file?", edit: "Change this file?" };

function Question({ ask, onAnswer }: { ask: FarRun["approvals"][number]; onAnswer: (decision: "allow" | "deny") => void }) {
  const [sent, setSent] = useState(false);
  const answer = (d: "allow" | "deny") => { setSent(true); onAnswer(d); };
  return (
    <section aria-label="Needs your OK" className="rise mt-4 border border-red bg-sheet p-4 text-left">
      <h3 className="font-serif text-[26px] leading-tight">{ASKS[ask.tool] ?? "Allow this?"}</h3>
      <p className="mt-0.5 text-[13px] text-ink-2">{ask.reason}</p>
      <pre className="mt-3 max-h-40 overflow-auto whitespace-pre-wrap break-all bg-slab px-3 py-2 font-mono text-[13px] text-on-slab">{ask.target}</pre>
      <div className="mt-3 flex gap-2">
        <button type="button" disabled={sent} onClick={() => answer("allow")} className="btn h-11 flex-1 justify-center">Allow once</button>
        <button type="button" disabled={sent} onClick={() => answer("deny")} className="btn btn-line h-11 flex-1 justify-center">Refuse</button>
      </div>
    </section>
  );
}

function Home({ token, onLocked }: { token: string; onLocked: () => void }) {
  const { talk, run, usable, online, problem, screen, send, tap, watch } = useLine(token, onLocked);
  const [text, setText] = useState("");
  const [monitor, setMonitor] = useState(-1);
  const end = useRef<HTMLDivElement>(null);
  const here = talk.far === true && talk.phase !== "off";
  const live = run !== null && ["running", "waiting", "queued"].includes(run.status);
  const phase = here ? talk.phase : live ? "working" : "off";
  const step = run?.steps.at(-1);
  const answer = run?.steps.filter((s) => s.kind === "text" && s.text?.trim()).at(-1)?.text;
  const title = !online ? "Connecting" : !usable ? "The model is loading" : run?.approvals.length && phase !== "listening" ? "I need your OK" : TITLES[phase];
  const status = problem || talk.note || (phase === "working" && step?.kind === "tool" ? doing(step) : run?.status === "failed" ? run.error : "");
  useEffect(() => { end.current?.scrollIntoView({ block: "end", behavior: "smooth" }); }, [answer]);

  const look = (n: number) => { setMonitor(n); watch(n); };
  const write = (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim()) return;
    send({ do: "say", text: text.trim() });
    setText("");
  };

  return (
    <main className="far" data-watching={monitor >= 0 || undefined}>
      <div className="far-space"><div className="far-planet"><RingChart phase={phase} /></div><div className="grain" /></div>
      <header className="relative flex h-14 shrink-0 items-center gap-3 px-5">
        <span className="font-serif text-[28px] leading-none">Juno</span>
        <span className={`size-2 rounded-full ${online ? "bg-ink" : "bg-red"}`} aria-hidden />
        <span className="flex-1" />
        {screen.allowed && <button type="button" aria-pressed={monitor >= 0} onClick={() => look(monitor < 0 ? 0 : -1)} className="btn btn-line">{monitor < 0 ? "Show screen" : "Hide screen"}</button>}
        {(live || here) && <button type="button" onClick={() => send({ do: "stop" })} className="btn">Stop</button>}
      </header>

      <div className="far-words">
        <div className={`mx-auto ${monitor >= 0 ? "far-cols max-w-[1500px]" : "max-w-[680px]"}`}>
          {monitor >= 0 && (
            <figure className="mb-5">
              {screen.url ? <img src={screen.url} alt="Your PC's screen" className="far-screen" />
                : <div className="far-screen grid aspect-video place-items-center px-6 text-center text-[14px] text-on-slab">{screen.why || "One moment"}</div>}
              <figcaption className="mt-2 flex items-center justify-between text-[13px] text-ink-2">
                <span>Only to look at</span>
                {screen.count > 1 && <button type="button" onClick={() => look((monitor + 1) % screen.count)} className="py-1 underline underline-offset-4">Monitor {monitor + 1} of {screen.count}</button>}
              </figcaption>
            </figure>
          )}
          <div className="text-center">
            <h1 role="status" className="font-serif text-[42px] leading-none">{title}</h1>
            <p className="mx-auto mt-2 min-h-[20px] max-w-md break-words text-[14px] text-ink-2">{status}</p>
            {run?.approvals.map((a) => <Question key={a.id} ask={a} onAnswer={(decision) => send({ do: "answer", id: a.id, decision })} />)}
            {talk.heard && (
              <section aria-label="Conversation" className="mt-5">
                <p className="mx-auto w-fit max-w-full bg-slab px-4 py-2 text-left text-[16px] text-on-slab">{talk.heard}</p>
                {answer && <div className="mt-4 text-left"><Markdown text={answer} /></div>}
                {!live && <button type="button" onClick={() => send({ do: "fresh" })} className="mt-3 py-2 text-[13px] text-ink-2 underline underline-offset-4">Start a new conversation</button>}
              </section>
            )}
            <div ref={end} />
          </div>
        </div>
      </div>

      <button type="button" className="far-tap" onClick={() => void tap()} disabled={!online || !usable || phase === "writing"}
        aria-label={phase === "listening" ? "Finish speaking" : phase === "off" ? "Start talking" : "Interrupt and talk"} />

      <form onSubmit={write} className="far-foot mx-auto flex max-w-xl gap-2">
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Or type here" aria-label="Message to Juno" enterKeyHint="send" maxLength={4000} className="field h-11 min-w-0 flex-1 bg-sheet px-4" />
        {text.trim() ? <button type="submit" disabled={!online || !usable} className="btn h-11">Send</button>
          : here && <button type="button" onClick={() => send({ do: "end" })} className="btn btn-line h-11 bg-sheet">End</button>}
      </form>
    </main>
  );
}

export function Remote() {
  const [token, setToken] = useState("");
  const lock = useCallback(() => setToken(""), []);
  return token ? <Home key={token} token={token} onLocked={lock} /> : <Door onIn={setToken} />;
}
