import { memo, useEffect, useRef } from "react";
import saturn from "../assets/saturn.webp";
import { sound, type Talk } from "../lib/voice";

const PLANET = 280;
/** How far the rings are tipped towards us; scripts/make-art.py draws the planet with the same angle. */
const OPEN = Math.sin(0.36);
const TILT = -20;
const W = 1040;
const H = 700;

/** The ring lines, with the dark Cassini gap between the wide B ring and the A ring. The last one is the red one. */
const RINGS = [...Array.from({ length: 11 }, (_, i) => 186 + i * 12), ...Array.from({ length: 5 }, (_, i) => 332 + i * 12), 416];
const LAST = RINGS.length - 1;
const POINTS = 168;
/** Seconds that a sound takes from one ring line to the next. */
const STEP = 0.032;
const HEIGHT = 46;

/** Real time for one orbit in days, and how far out it is on the chart. */
const MOONS = [
  { name: "Rhea", start: 0.42, days: 4.52, r: 452, dot: 9, label: 1.5 },
  { name: "Titan", start: 0.93, days: 15.95, r: 505, dot: 13, label: 1.05 },
];
const SECONDS_PER_DAY = 14;

const rad = (degrees: number) => (degrees * Math.PI) / 180;
const place = (r: number, angle: number): [number, number] => {
  const x = r * Math.cos(angle), y = r * OPEN * Math.sin(angle), t = rad(TILT);
  return [x * Math.cos(t) - y * Math.sin(t), x * Math.sin(t) + y * Math.cos(t)];
};

/** A wave that runs around the ring: a few smooth swells, so that it looks like a voice and not like noise. */
function wave(angle: number, t: number): number {
  const swell = 0.55 + 0.45 * Math.sin(angle * 2 - t * 0.9 + 1.3 * Math.sin(angle + t * 0.4));
  const ends = 0.3 + 0.7 * Math.sin(angle) ** 2;  // calmer at the tips, where the lines run upwards
  return ends * swell * (0.5 * Math.sin(angle * 9 + t * 3.1) + 0.32 * Math.sin(angle * 16 - t * 4.3 + 1) + 0.18 * Math.sin(angle * 27 + t * 5.7 + 2));
}

/** Saturn, whose rings carry the sound: your voice runs in to the planet in red, Juno's runs out from it.
    Soft is for behind words: CSS blurs it, so it is drawn small, which costs far less. */
export const RingChart = memo(function RingChart({ phase, soft = false }: { phase: Talk["phase"]; soft?: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const moons = useRef<(HTMLDivElement | null)[]>([]);
  const now = useRef(phase);
  const small = useRef(soft);
  const wake = useRef(() => {});

  useEffect(() => {
    const flights = MOONS.map((m, i) => moons.current[i]!.animate(
      Array.from({ length: 73 }, (_, n) => ({ transform: `translate(${place(m.r, (n / 72) * -2 * Math.PI).map((v) => `${v.toFixed(1)}px`).join(", ")})` })),
      { duration: m.days * SECONDS_PER_DAY * 1000, iterations: Infinity, delay: -m.start * m.days * SECONDS_PER_DAY * 1000 },
    ));
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) flights.forEach((f) => f.pause());
    return () => flights.forEach((f) => f.cancel());
  }, []);

  useEffect(() => {
    const el = canvas.current!;
    const g = el.getContext("2d")!;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const large = window.matchMedia("(min-width: 1300px) and (min-height: 900px)");  // theme.css makes it bigger then
    const planet = new Image();
    const heard: number[] = [];          // the loudness of the last second, newest first, 60 a second
    let loud = 0, red = 0, work = 0, inward = true, last = 0, frame = 0;
    let ink = "", accent = "";

    const colours = () => {
      const css = getComputedStyle(el);
      ink = css.getPropertyValue("--color-ink");
      accent = css.getPropertyValue("--color-red");
    };

    /** Cuts the rings' shape out of the planet where they pass in front of it, so that their lines can be seen. */
    const band = (inner: number, outer: number) => {
      g.beginPath();
      g.ellipse(0, 0, outer, outer * OPEN, 0, 0, Math.PI);
      g.ellipse(0, 0, inner, inner * OPEN, 0, Math.PI, 0, true);
      g.fill();
    };

    const half = (front: boolean, t: number) => {
      if (front) {
        g.save();
        g.beginPath();
        g.arc(0, 0, PLANET / 2, 0, 2 * Math.PI);
        g.clip();
        g.globalCompositeOperation = "destination-out";
        g.globalAlpha = 1;
        band(183, 309);
        band(329, 383);
        g.restore();
      }
      RINGS.forEach((r, i) => {
        const late = Math.round((inward ? LAST - i : i) * STEP * 60);
        const level = heard[late] ?? 0;
        const from = front ? 0 : Math.PI;
        g.beginPath();
        for (let n = 0; n <= POINTS / 2; n++) {
          const a = from + (n / POINTS) * 2 * Math.PI;
          let up = level * HEIGHT * wave(a + i * 0.035, t);
          if (work > 0.01) {             // one swell goes round and round while Juno works
            const away = Math.abs(((a - t * 1.5 + i * 0.05) % (2 * Math.PI) + 3 * Math.PI) % (2 * Math.PI) - Math.PI);
            up += work * (8 + 18 * Math.sin(a) ** 2) * Math.exp(-((away / 0.34) ** 2));
          }
          const x = r * Math.cos(a), y = r * OPEN * Math.sin(a) - up;
          if (n) g.lineTo(x, y); else g.moveTo(x, y);
        }
        const lit = Math.min(1, level * 1.6);
        g.lineWidth = i === LAST ? 1.6 : 1 + 0.5 * lit;
        if (i === LAST) { g.strokeStyle = accent; g.globalAlpha = 1; g.stroke(); return; }
        const plain = (i < 11 ? 0.42 + 0.03 * i : 0.55) + 0.4 * lit * (1 - red);
        g.strokeStyle = ink;
        g.globalAlpha = Math.min(1, plain) * (1 - red * lit);
        g.stroke();
        if (red * lit > 0.02) { g.strokeStyle = accent; g.globalAlpha = red * lit; g.stroke(); }
      });
      g.globalAlpha = 1;
    };

    const draw = (t: number) => {
      const size = small.current ? 0.5 : (window.devicePixelRatio || 1) * (large.matches ? 1.25 : 1);
      if (el.width !== Math.round(W * size)) { el.width = Math.round(W * size); el.height = Math.round(H * size); }
      g.setTransform(size, 0, 0, size, (W / 2) * size, (H / 2) * size);
      g.clearRect(-W / 2, -H / 2, W, H);
      g.rotate(rad(TILT));
      half(false, t);
      if (planet.complete && planet.naturalWidth) g.drawImage(planet, -PLANET / 2, -PLANET / 2, PLANET, PLANET);
      half(true, t);
    };

    const tick = (at: number) => {
      frame = 0;
      if (at - last < 21) { next(); return; }  // about 40 pictures a second is smooth enough, and the model needs the card
      const p = now.current;
      const dt = Math.min(0.1, (at - last) / 1000 || 0.016);
      last = at;
      const heardNow = (p === "listening" || p === "speaking") && at - sound.at < 250 ? sound.level : 0;
      loud += (heardNow - loud) * (1 - Math.exp(-dt / (heardNow > loud ? 0.045 : 0.16)));
      for (let n = Math.max(1, Math.round(dt * 60)); n > 0; n--) heard.unshift(loud);
      heard.length = Math.min(heard.length, 60);
      if (p === "listening") inward = true;
      if (p === "speaking") inward = false;
      const towards = (from: number, to: number) => from + (to - from) * (1 - Math.exp(-dt / 0.25));
      red = towards(red, p === "speaking" || p === "working" ? 0 : 1);
      work = towards(work, p === "working" || p === "writing" ? 1 : 0);
      draw(at / 1000);
      // With nothing to hear the picture stands still and costs nothing.
      if (p !== "off" || work > 0.01 || heard.some((h) => h > 0.004)) next();
    };
    const next = () => { if (!frame && !still) frame = requestAnimationFrame(tick); };
    wake.current = () => { draw(last / 1000); next(); };

    const paint = () => { colours(); draw(last / 1000); };
    planet.onload = paint;
    planet.src = saturn;
    paint();
    next();
    const theme = new MutationObserver(paint);
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    window.addEventListener("resize", paint);
    return () => { cancelAnimationFrame(frame); wake.current = () => {}; planet.onload = null; theme.disconnect(); window.removeEventListener("resize", paint); };
  }, []);

  useEffect(() => { now.current = phase; small.current = soft; wake.current(); }, [phase, soft]);

  return (
    <div className="chart" aria-hidden>
      <svg className="fade pointer-events-none" width="2400" height="2000" viewBox="-1200 -1000 2400 2000" style={{ left: -1200, top: -1000 }}>
        <g stroke="var(--color-rule)" fill="none">
          <path d="M-1200 0H1200M0-1000V215" />
          <g transform={`rotate(${TILT})`}>
            <path strokeDasharray="7 7" d="M0-1000V215" />
            {MOONS.map((m) => <ellipse key={m.name} strokeDasharray="3 3" rx={m.r} ry={m.r * OPEN} />)}
          </g>
        </g>
        <g stroke="var(--color-ink)">
          {[-560, -420, -280].map((n) => <path key={n} d={`M${n - 5} -205h10M${n} -210v10`} />)}
          {[140, 280].map((n) => <path key={n} d={`M${n - 5} 200h10M${n} 195v10`} />)}
        </g>
      </svg>
      <canvas ref={canvas} className="fade max-w-none" style={{ width: W, height: H, left: -W / 2, top: -H / 2 }} />
      {MOONS.map((m, i) => (
        <div key={m.name} ref={(e) => { moons.current[i] = e; }} className="ring-moon" style={{ width: m.dot, height: m.dot, left: -m.dot / 2, top: -m.dot / 2 }} />
      ))}
      {MOONS.map((m, i) => {
        const [x, y] = place(m.r, m.label);
        return <span key={m.name} className="note fade whitespace-nowrap max-lg:hidden" style={{ left: x + 6, top: y + 4, animationDelay: `${0.5 + i * 0.12}s` }}>{m.name} {m.days} d</span>;
      })}
    </div>
  );
});
