let audioCtx: AudioContext | null = null;

function getAudioContext(): AudioContext | null {
  try {
    if (!audioCtx) audioCtx = new AudioContext();
    if (audioCtx.state === "suspended") void audioCtx.resume();
    return audioCtx;
  } catch {
    return null;
  }
}

/**
 * Build a shared output chain: gentle lowpass for warmth + a compressor that
 * acts as a soft limiter so layered notes never clip or sound harsh.
 */
function createOutputChain(ctx: AudioContext, masterVolume: number): GainNode {
  const master = ctx.createGain();
  master.gain.value = masterVolume;

  const lowpass = ctx.createBiquadFilter();
  lowpass.type = "lowpass";
  lowpass.frequency.value = 5200;
  lowpass.Q.value = 0.4;

  const comp = ctx.createDynamicsCompressor();
  comp.threshold.value = -18;
  comp.knee.value = 24;
  comp.ratio.value = 4;
  comp.attack.value = 0.003;
  comp.release.value = 0.25;

  master.connect(lowpass);
  lowpass.connect(comp);
  comp.connect(ctx.destination);
  return master;
}

/**
 * A warm synth note: stacked triangle voices (with light chorus detune) and a
 * sine sub, shaped by a per-note lowpass sweep and a smooth pluck envelope.
 * Rounded and modern rather than a sharp bell or buzzy beep.
 */
function synthNote(
  ctx: AudioContext,
  dest: AudioNode,
  freq: number,
  start: number,
  duration: number,
  volume: number,
) {
  const t0 = ctx.currentTime + start;

  const filter = ctx.createBiquadFilter();
  filter.type = "lowpass";
  filter.Q.value = 0.7;
  filter.frequency.setValueAtTime(4200, t0);
  filter.frequency.exponentialRampToValueAtTime(1300, t0 + duration);

  const voice = ctx.createGain();
  filter.connect(voice);
  voice.connect(dest);
  voice.gain.setValueAtTime(0.0001, t0);
  voice.gain.exponentialRampToValueAtTime(volume, t0 + 0.014);
  voice.gain.exponentialRampToValueAtTime(volume * 0.5, t0 + duration * 0.45);
  voice.gain.exponentialRampToValueAtTime(0.0001, t0 + duration);

  const voices: Array<{
    f: number;
    type: OscillatorType;
    g: number;
    detune: number;
  }> = [
    { f: freq, type: "triangle", g: 1, detune: 0 },
    { f: freq, type: "triangle", g: 0.45, detune: 7 },
    { f: freq / 2, type: "sine", g: 0.5, detune: 0 },
  ];

  for (const v of voices) {
    const osc = ctx.createOscillator();
    osc.type = v.type;
    osc.frequency.value = v.f;
    osc.detune.value = v.detune;
    const g = ctx.createGain();
    g.gain.value = v.g;
    osc.connect(g);
    g.connect(filter);
    osc.start(t0);
    osc.stop(t0 + duration + 0.12);
  }
}

/** Soft rising two-tone when the agent needs an answer. */
export function playChime() {
  const ctx = getAudioContext();
  if (!ctx) return;

  const out = createOutputChain(ctx, 0.45);
  synthNote(ctx, out, 783.99, 0, 0.6, 0.34); // G5
  synthNote(ctx, out, 1046.5, 0.14, 0.75, 0.3); // C6
}
