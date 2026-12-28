import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, apiFetch } from "./api";

/** Sent in the window when Settings has saved a voice setting. */
export const VOICE_SAVED = "juno-voice-saved";

export type VoiceState = "off" | "starting" | "listening" | "transcribing" | "speaking";

interface VoiceEvent { event: string; text?: string; value?: number | string; message?: string }

/** The spoken conversation with the agent, run by sidecar/voice_talk.py. */
export interface Talk {
  phase: "off" | "starting" | "listening" | "writing" | "working" | "speaking";
  /** The agent task this conversation is. */
  run: string;
  heard: string;
  note: string;
  /** It listens for its name, so the small Juno is kept ready. */
  wake?: boolean;
  /** The conversation is held on another device. */
  far?: boolean;
  /** Which other device is connected, and whether it sees the screen. */
  away?: string;
}
const NO_TALK: Talk = { phase: "off", run: "", heard: "", note: "" };
type Order = { do: "start" | "stop" | "cancel" | "say" | "say_end" | "hush"; text?: string };

/** How loud it is right now, 0 to 1: you while the mic listens, Juno while it talks. It arrives 15
 *  times a second, so it is read by the drawing on the Voice page and never redraws the page itself. */
export const sound = { level: 0, at: 0 };

const NOTE_TIME = 5000;

/** Dictation, reading aloud and conversations, done by voice.py on this PC. `onText` gets what
 *  was said. */
export function useVoice(onText: (text: string) => void) {
  const [state, setState] = useState<VoiceState>("off");
  const [level, setLevel] = useState(0);
  const [note, setNote] = useState("");
  const [talk, setTalk] = useState<Talk>(NO_TALK);
  const heard = useRef(onText);
  const levels = useRef(true);           // only dictation in Chat shows how loud you are
  useEffect(() => { heard.current = onText; levels.current = talk.phase === "off" && state !== "speaking"; });

  const events = useRef<AbortController | null>(null);
  const waiting = useRef<Order[]>([]);
  const sending = useRef(false);

  useEffect(() => {
    if (!note) return;
    const id = window.setTimeout(() => setNote(""), NOTE_TIME);
    return () => clearTimeout(id);
  }, [note]);

  const handle = useCallback((e: VoiceEvent) => {
    if (e.event === "listening" || e.event === "transcribing" || e.event === "speaking") setState(e.event);
    else if (e.event === "level") {
      sound.level = Number(e.value ?? 0);
      sound.at = performance.now();
      if (levels.current) setLevel(sound.level);
    }
    else if (e.event === "talk") {
      const now = e as unknown as Talk;
      setTalk(now);
      setLevel(0);
    }
    else if (e.event === "text") heard.current(e.text ?? "");
    else if (e.event === "nothing_heard") setNote("I didn't hear anything. Try again a bit closer to the mic.");
    else if (e.event === "error") setNote(e.message ?? "Voice didn't work. Try again.");
    else if (e.event === "idle") { setState("off"); setLevel(0); }
  }, []);

  /** Opens the line that events arrive on, and resolves once it is open. */
  const connect = useCallback(async () => {
    if (events.current) return;
    const line = new AbortController();
    events.current = line;
    try {
      const res = await apiFetch("/voice/events", { signal: line.signal });
      if (!res.ok || !res.body) throw new Error("Voice isn't available.");
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      void (async () => {
        let held = "";
        try {
          for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            const parts = (held + value).split("\n\n");
            held = parts.pop() ?? "";
            for (const part of parts) if (part.startsWith("data: ")) handle(JSON.parse(part.slice(6)));
          }
        } catch { /* the engine closed or this window is closing */ }
        if (events.current === line) { events.current = null; setState("off"); setTalk((t) => ({ ...t, phase: "off" })); }
      })();
    } catch (e) {
      if (events.current === line) events.current = null;
      throw e;
    }
  }, [handle]);

  useEffect(() => () => { events.current?.abort(); events.current = null; }, []);

  /** Stays connected, so that a conversation started with the hotkey shows too. */
  const open = useCallback(() => {
    const again = () => { connect().catch(() => {}); };
    again();
    const id = window.setInterval(again, 3000);
    return () => clearInterval(id);
  }, [connect]);

  /** Sends orders one at a time, so the words of an answer arrive in order. */
  const send = useCallback(async (order: Order) => {
    const last = waiting.current.at(-1);
    if (order.do === "say" && last?.do === "say") last.text = (last.text ?? "") + (order.text ?? "");
    else waiting.current.push({ ...order });
    if (sending.current) return;
    sending.current = true;
    try {
      while (waiting.current.length) {
        await connect();
        await api("/voice", "POST", waiting.current.shift());
      }
    } catch (e) {
      waiting.current = [];
      setState("off");
      setNote(e instanceof Error ? e.message : "Voice didn't work. Try again.");
    } finally {
      sending.current = false;
    }
  }, [connect]);

  const converse = useCallback(async (order: "tap" | "stop" | "end" | "fresh") => {
    try {
      await connect();
      await api("/voice/talk", "POST", { do: order });
    } catch (e) {
      setTalk((t) => ({ ...t, note: e instanceof Error ? e.message : "Voice didn't work. Try again." }));
    }
  }, [connect]);

  const actions = useMemo(() => ({
    converse,
    listen: () => { setNote(""); setLevel(0); setState("starting"); void send({ do: "start" }); },
    finish: () => void send({ do: "stop" }),
    cancel: () => void send({ do: "cancel" }),
    say: (text: string) => void send({ do: "say", text }),
    sayEnd: () => void send({ do: "say_end" }),
    hush: () => void send({ do: "hush" }),
  }), [send, converse]);

  return { state, level, note, talk, open, ...actions };
}

export type VoiceControls = ReturnType<typeof useVoice>;
