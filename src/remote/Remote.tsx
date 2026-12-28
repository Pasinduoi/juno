import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { MicGlyph } from "../components/Glyphs";
import { Markdown } from "../components/Markdown";
import { RingChart } from "../components/RingChart";
import { doing } from "../components/agent/steps";
import type { Talk } from "../lib/voice";
import { useLine, type FarRun } from "./line";
import { pair, signIn } from "./passkey";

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
      <div className="grain" />
      <form onSubmit={go} className="relative mx-auto flex w-full max-w-md shrink-0 flex-col gap-4 px-6 pt-[10dvh] text-center">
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
      <Saturn phase="off" size="home" />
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

/** Only to look at: its rings show who is talking, and how loud. Behind words it is faint and blurred. */
function Saturn({ phase, size }: { phase: Talk["phase"]; size: "home" | "voice" | "work" | "behind" }) {
  return <div className="far-stage" data-size={size} data-hears={phase === "listening" || undefined} aria-hidden><div className="far-planet"><RingChart phase={phase} soft={size === "behind"} /></div></div>;
}

const IDEAS = ["What's open on my PC?", "Give me today's news", "What can you do for me?"];

function Home({ token, onLocked }: { token: string; onLocked: () => void }) {
  const { talk, run, usable, online, problem, screen, opening, send, tap, cancel, watch } = useLine(token, onLocked);
  const [text, setText] = useState("");
  const [monitor, setMonitor] = useState(-1);
  const [big, setBig] = useState(false);
  const thread = useRef<HTMLDivElement>(null);
  const live = run !== null && ["running", "waiting", "queued"].includes(run.status);
  const here = talk.far === true && talk.phase !== "off";
  const phase: Talk["phase"] = opening ? "starting" : here ? talk.phase : live ? "working" : "off";
  const voice = phase === "starting" || phase === "listening" || phase === "writing" || phase === "speaking";
  const ready = online && usable;

  const did = run?.steps.filter((s) => s.kind === "tool") ?? [];
  const answer = run?.steps.filter((s) => s.kind === "text" && s.text?.trim()).at(-1)?.text;
  const asks = run?.approvals ?? [];
  const begun = talk.heard !== "";
  const words = begun || asks.length > 0;
  const watching = monitor >= 0;
  // The newest words stay in view, unless you scrolled up to read.
  const follow = useRef({ on: true, top: 0 });
  const scrolled = () => {
    const el = thread.current!, up = el.scrollTop < follow.current.top;
    if (el.scrollHeight - el.scrollTop - el.clientHeight < 24) follow.current.on = true;
    else if (up) follow.current.on = false;
    follow.current.top = el.scrollTop;
  };
  useEffect(() => { follow.current.on = true; }, [talk.heard, asks.length]);
  useEffect(() => { if (follow.current.on) thread.current?.scrollTo({ top: thread.current.scrollHeight, behavior: "smooth" }); }, [answer, talk.heard, did.length, asks.length]);
  // The keyboard or the PC's screen takes some of the room: then the end stays in view too.
  useEffect(() => {
    const el = thread.current;
    if (!el) return;
    const room = new ResizeObserver(() => { if (follow.current.on) el.scrollTop = el.scrollHeight; });
    room.observe(el);
    return () => room.disconnect();
  }, [words]);
  useEffect(() => { if (!screen.url) setBig(false); }, [screen.url]);

  const look = (n: number) => { setMonitor(n); watch(n); };
  const say = (words: string) => { if (words.trim() && ready) { send({ do: "say", text: words.trim() }); setText(""); } };

  // What is happening, what the big button does about it, and the way out. Always in the same three places.
  const state = !online ? "Connecting to your PC" : !usable ? "Getting the model ready" : asks.length && !voice ? "Juno needs your OK"
    : { off: "Ready", starting: "Turning on the mic", listening: "I'm listening", writing: "Got it", working: "Working on it", speaking: "Juno is talking" }[phase];
  const hint = problem || talk.note || (!ready ? "" : phase === "listening" ? "Pause when you're done." : asks.length ? "See the question above."
    : phase === "working" && did.at(-1)?.status === "running" ? doing(did.at(-1)!) : run?.status === "failed" && !live ? run.error : "");
  const main = phase === "listening" ? "Done" : phase === "speaking" ? "Interrupt" : "Talk";
  const out = phase === "listening" || phase === "starting" ? { label: "Cancel", go: cancel } : live || here ? { label: "Stop", go: () => send({ do: "stop" }) } : null;

  return (
    <main className="far" data-watching={watching || undefined}>
      <div className="grain" />
      <header className="far-head">
        <span className="font-serif text-[30px] leading-none">Juno</span>
        <span className="flex-1" />
        {begun && !live && !here && <button type="button" onClick={() => send({ do: "fresh" })} className="btn btn-line">New</button>}
        {screen.allowed && <button type="button" aria-pressed={watching} onClick={() => look(watching ? -1 : 0)} className={`btn ${watching ? "" : "btn-line"}`}>{watching ? "Hide screen" : "See my PC"}</button>}
      </header>

      <div className="far-body">
        {watching && (
          <figure className="far-watch">
            {screen.url ? <button type="button" onClick={() => setBig(true)} aria-label="Make the screen bigger" className="block w-full"><img src={screen.url} alt="Your PC's screen" className="far-screen" /></button>
              : <div className="far-screen grid aspect-video place-items-center px-6 text-center text-[14px] text-on-slab">{screen.why || "One moment"}</div>}
            <figcaption className="mt-1 flex min-h-8 items-center justify-between text-[13px] text-ink-2">
              <span>{screen.url ? "Press it to make it bigger" : ""}</span>
              {screen.count > 1 && <button type="button" onClick={() => look((monitor + 1) % screen.count)} className="py-1.5 underline underline-offset-4">Monitor {monitor + 1} of {screen.count}</button>}
            </figcaption>
          </figure>
        )}
        <div className="far-talk">
          {words ? (
            <div ref={thread} onScroll={scrolled} className="far-thread" aria-label="Conversation">
              {begun && <p className="rise ml-auto w-fit max-w-[88%] bg-slab px-4 py-2.5 text-[16px] text-on-slab">{talk.heard}</p>}
              {live && did.length > 0 && (
                <ol className="mt-4 border-l border-rule pl-3 text-[13px] leading-relaxed text-ink-2">
                  {did.slice(-3).map((s) => <li key={s.id} className="truncate">{doing(s)}</li>)}
                </ol>
              )}
              {answer && <div className="mt-4"><Markdown text={answer} /></div>}
              {asks.map((a) => <Question key={a.id} ask={a} onAnswer={(decision) => send({ do: "answer", id: a.id, decision })} />)}
            </div>
          ) : !voice && !watching && (
            <div className="far-hello">
              <h1 className="font-serif text-[44px] leading-[1.02]">What should I do on your PC?</h1>
              <div className="mt-5 flex flex-wrap gap-2">
                {IDEAS.map((idea) => <button key={idea} type="button" disabled={!ready} onClick={() => say(idea)} className="far-idea">{idea}</button>)}
              </div>
            </div>
          )}
          <Saturn phase={phase} size={words ? "behind" : voice ? "voice" : watching ? "work" : "home"} />
        </div>
      </div>

      <footer className="far-dock">
        <div className="mx-auto w-full max-w-3xl">
          <div className="flex min-h-12 items-center gap-3">
            <div role="status" className="min-w-0 flex-1">
              <p className="flex items-center gap-2 text-[16px] font-semibold"><span className={`size-2 shrink-0 rounded-full ${ready && phase !== "listening" ? "bg-ink" : "bg-red"}`} aria-hidden />{state}</p>
              {hint && <p className={`mt-0.5 text-[13px] ${problem || talk.note ? "text-red-deep" : "truncate text-ink-2"}`}>{hint}</p>}
            </div>
            {out && <button type="button" onClick={out.go} className="btn btn-line h-11 px-5">{out.label}</button>}
          </div>
          <form onSubmit={(e) => { e.preventDefault(); say(text); }} className="mt-2 flex gap-2">
            {!voice && <input value={text} onChange={(e) => setText(e.target.value)} placeholder={begun ? "Add something" : "Type a task"} aria-label="Message to Juno" enterKeyHint="send" maxLength={4000} className="field h-14 min-w-0 flex-1 px-4" />}
            {text.trim() && !voice ? <button type="submit" disabled={!ready} className="btn h-14 px-6 text-[16px]">Send</button> : (
              <button type="button" onClick={() => void tap()} disabled={!ready || phase === "starting" || phase === "writing"} data-live={phase === "listening" || undefined} className={`far-main ${voice ? "flex-1" : ""}`}>
                {phase !== "listening" && <MicGlyph />}{phase === "starting" || phase === "writing" ? "One moment" : main}
              </button>
            )}
          </form>
        </div>
      </footer>

      {big && screen.url && (
        <div className="far-big" role="dialog" aria-label="Your PC's screen">
          <img src={screen.url} alt="Your PC's screen" />
          <button type="button" onClick={() => setBig(false)} className="btn fixed right-4 top-[calc(16px+env(safe-area-inset-top))] h-11 px-5">Close</button>
        </div>
      )}
    </main>
  );
}

export function Remote() {
  const [token, setToken] = useState("");
  const lock = useCallback(() => setToken(""), []);
  return token ? <Home key={token} token={token} onLocked={lock} /> : <Door onIn={setToken} />;
}
