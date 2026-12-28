import { useCallback, useEffect, useRef, useState } from "react";
import type { Approval, RunStatus, Step } from "../lib/agent";
import { sound, type Talk } from "../lib/voice";

export interface FarRun { id: string; status: RunStatus; error: string; steps: Step[]; approvals: Pick<Approval, "id" | "tool" | "target" | "reason">[] }
export type Order =
  | { do: "here" | "tap" | "end" | "stop" | "fresh" } | { do: "say"; text: string }
  | { do: "answer"; id: string; decision: "allow" | "deny" } | { do: "watch"; monitor: number };

/** Sound in and out of this device. Browsers only allow it after a tap. */
class Sound {
  private ctx: AudioContext | null = null;
  private mic: MediaStream | null = null;
  private playing = new Set<AudioBufferSourceNode>();
  private until = 0;
  private nodes: AudioNode[] = [];
  private levels: { at: number; level: number }[] = [];
  onSound: (pcm: ArrayBuffer) => void = () => {};
  wanted = false;

  async open() {
    // After a call or a locked screen a phone may never wake the old one up, so then it gets a new one.
    if (this.ctx && !(await this.awake(this.ctx))) this.end();
    this.ctx ??= new AudioContext({ latencyHint: "interactive" });
    void this.ctx.resume();
    if (this.mic?.active && this.nodes.length) return;
    this.mic = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    await this.ctx.audioWorklet.addModule("/mic.js");
    const node = new AudioWorkletNode(this.ctx, "mic", { numberOfOutputs: 0 });
    node.port.onmessage = (e: MessageEvent<ArrayBuffer>) => { if (this.wanted && !this.speaking) this.onSound(e.data); };
    const source = this.ctx.createMediaStreamSource(this.mic);
    source.connect(node);
    this.nodes = [source, node];  // held on to, because Safari may otherwise clear them away
    if (!(await this.awake(this.ctx))) throw new Error("no sound");
  }

  private async awake(ctx: AudioContext) {
    if (ctx.state === "running") return true;
    await Promise.race([ctx.resume().catch(() => {}), new Promise((r) => window.setTimeout(r, 1200))]);
    return (ctx.state as string) === "running";
  }

  get speaking() { return this.ctx !== null && this.ctx.currentTime < this.until; }

  play(rate: number, pcm: Int16Array) {
    if (!this.ctx) return;
    if (!rate) return this.hush();
    const buffer = this.ctx.createBuffer(1, pcm.length, rate);
    const out = buffer.getChannelData(0);
    let sum = 0;
    for (let i = 0; i < pcm.length; i++) { out[i] = pcm[i] / 32768; sum += out[i] * out[i]; }
    const node = this.ctx.createBufferSource();
    node.buffer = buffer;
    node.connect(this.ctx.destination);
    node.onended = () => this.playing.delete(node);
    this.playing.add(node);
    // A little room at the start of each answer, for a line that isn't steady.
    const at = this.until > this.ctx.currentTime ? this.until : this.ctx.currentTime + 0.18;
    node.start(at);
    this.until = at + buffer.duration;
    this.levels.push({ at, level: Math.min(1, Math.max(0, (20 * Math.log10(Math.sqrt(sum / pcm.length) + 1e-6) + 42) / 32)) });
  }

  /** How loud Juno is at this moment, for the rings. */
  now() {
    let level = 0;
    while (this.ctx && this.levels.length && this.levels[0].at <= this.ctx.currentTime) level = this.levels.shift()!.level;
    return level;
  }

  hush() { this.playing.forEach((n) => { try { n.stop(); } catch { /* it had ended */ } }); this.playing.clear(); this.levels = []; this.until = 0; }

  /** Lets go of the mic, so that the device shows it is off. */
  close() { this.wanted = false; this.nodes.forEach((n) => n.disconnect()); this.nodes = []; this.mic?.getTracks().forEach((t) => t.stop()); this.mic = null; }
  end() { this.hush(); this.close(); void this.ctx?.close(); this.ctx = null; }
}

const OFF: Talk = { phase: "off", run: "", heard: "", note: "" };

/** The line to Juno on the PC. It closes when the page has been hidden for a while. */
export function useLine(token: string, onLocked: () => void) {
  const [talk, setTalk] = useState<Talk>(OFF);
  const [run, setRun] = useState<FarRun | null>(null);
  const [usable, setUsable] = useState(false);
  const [online, setOnline] = useState(false);
  const [problem, setProblem] = useState("");
  const [opening, setOpening] = useState(false);  // from the press until the PC says that it listens
  const [screen, setScreen] = useState<{ url: string; count: number; why: string; allowed: boolean }>({ url: "", count: 1, why: "", allowed: false });
  const socket = useRef<WebSocket | null>(null);
  const audio = useRef<Sound | null>(null);
  const locked = useRef(onLocked);
  const monitor = useRef(-1);
  const press = useRef(0);
  useEffect(() => { locked.current = onLocked; });

  const send = useCallback((order: Order) => { if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(JSON.stringify(order)); }, []);

  useEffect(() => {
    const ears = audio.current = new Sound();
    ears.onSound = (pcm) => { if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(pcm); };
    let over = false, again = 0, picture = "";

    const connect = () => {
      const ws = socket.current = new WebSocket(`${location.origin.replace("http", "ws")}/api/live`);
      ws.binaryType = "arraybuffer";
      ws.onopen = () => { ws.send(JSON.stringify({ token })); if (monitor.current >= 0) ws.send(JSON.stringify({ do: "watch", monitor: monitor.current })); setOnline(true); };
      ws.onmessage = (e) => {
        if (typeof e.data !== "string") {
          const kind = new DataView(e.data).getUint8(0);
          if (kind === 1) ears.play(new DataView(e.data).getUint32(1, true), new Int16Array(e.data.slice(5)));
          else {
            const next = URL.createObjectURL(new Blob([e.data.slice(2)], { type: "image/jpeg" })), before = picture;
            picture = next;
            if (before) window.setTimeout(() => URL.revokeObjectURL(before), 1000);
            if (monitor.current >= 0) setScreen((s) => ({ ...s, url: next, count: new DataView(e.data).getUint8(1), why: "" }));
          }
          return;
        }
        const m = JSON.parse(e.data);
        if (m.event === "talk") {
          setTalk(m);
          if (m.far && m.phase === "listening") setOpening(false);
          ears.wanted = m.far && (m.phase === "starting" || m.phase === "listening");
          if (!m.far || m.phase === "off") ears.close();
        } else if (m.event === "level") {
          if (!ears.speaking) { sound.level = Number(m.value ?? 0); sound.at = performance.now(); }
        } else if (m.event === "run") { setRun(m.run); setUsable(m.usable); setScreen((s) => ({ ...s, allowed: m.screen })); }
        else if (m.event === "screen") setScreen((s) => ({ ...s, why: m.why, url: m.why ? "" : s.url }));
        else if (m.event === "problem") { setProblem(m.message); setOpening(false); ears.close(); }
      };
      ws.onclose = (e) => {
        setOnline(false);
        setOpening(false);
        setTalk((t) => ({ ...t, phase: "off" }));
        ears.hush(); ears.close();
        if (over) return;
        if (e.code === 4401 || e.code === 1008) locked.current();
        else if (document.visibilityState === "visible") again = window.setTimeout(connect, 1500);
      };
    };
    connect();

    const here = window.setInterval(() => { if (document.visibilityState === "visible" && socket.current?.readyState === WebSocket.OPEN) socket.current.send('{"do":"here"}'); }, 10_000);
    const back = () => {
      if (document.visibilityState !== "visible") return;
      if (socket.current && socket.current.readyState > WebSocket.OPEN) { clearTimeout(again); connect(); }
      else if (socket.current?.readyState === WebSocket.OPEN) socket.current.send('{"do":"here"}');
    };
    document.addEventListener("visibilitychange", back);
    const beat = window.setInterval(() => { if (ears.speaking) { const level = ears.now(); if (level) sound.level = level; sound.at = performance.now(); } }, 40);
    return () => {
      over = true;
      clearInterval(here); clearInterval(beat); clearTimeout(again);
      document.removeEventListener("visibilitychange", back);
      socket.current?.close();
      ears.end();
      if (picture) URL.revokeObjectURL(picture);
    };
  }, [token]);

  useEffect(() => {
    if (!problem) return;
    const id = window.setTimeout(() => setProblem(""), 6000);
    return () => clearTimeout(id);
  }, [problem]);

  const listening = talk.far === true && talk.phase === "listening";
  const tap = useCallback(async () => {
    setProblem("");
    if (listening) return send({ do: "tap" });  // that was everything
    setOpening(true);
    const mine = ++press.current;
    try {
      await audio.current!.open();
    } catch (e) {
      setOpening(false);
      setProblem(e instanceof DOMException && e.name === "NotAllowedError" ? "The mic is blocked. Allow it for this page in your browser's settings, or type instead." : "The mic didn't start. Press Talk again, or type instead.");
      return;
    }
    if (press.current !== mine) return audio.current!.close();  // cancelled meanwhile
    audio.current!.hush();
    send({ do: "tap" });
  }, [send, listening]);

  const cancel = useCallback(() => {
    press.current++;
    setOpening(false);
    audio.current!.close();
    send({ do: "end" });
  }, [send]);

  // The voice program can need some seconds to start. After that, say so.
  useEffect(() => {
    if (!opening) return;
    const id = window.setTimeout(() => { setOpening(false); setProblem("Your PC didn't start listening. Press Talk again."); }, 25_000);
    return () => clearTimeout(id);
  }, [opening]);

  const watch = useCallback((n: number) => {
    monitor.current = n;
    send({ do: "watch", monitor: n });
    if (n < 0) setScreen((s) => ({ ...s, url: "", why: "" }));
  }, [send]);

  return { talk, run, usable, online, problem, screen, opening, send, tap, cancel, watch };
}
