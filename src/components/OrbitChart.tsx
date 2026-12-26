import { memo, useEffect, useRef } from "react";
import jupiter from "../assets/jupiter.webp";

const PLANET = 300;
/** Starting point (0-1), real time for one orbit in days, and orbit width on the chart. */
const MOONS = [
  { name: "Io", start: 0.62, days: 1.77, width: 408, dot: 8 },
  { name: "Europa", start: 0.9, days: 3.55, width: 524, dot: 7 },
  { name: "Ganymede", start: 0.08, days: 7.15, width: 700, dot: 12 },
  { name: "Callisto", start: 0.7, days: 16.69, width: 980, dot: 10 },
];
const SECONDS_PER_DAY = 14;

/** Juno's stretched orbit. The planet sits at one focus, as it does in space. */
const A = 372;
const E = 0.56;
const B = A * Math.sqrt(1 - E * E);
const TILT = -38;
const TILTED = (TILT * Math.PI) / 180;
const LAP = 36_000;
/** The far end of the orbit, where its name stands. */
const FAR = { x: -A * (1 + E) * Math.cos(TILTED), y: -A * (1 + E) * Math.sin(TILTED) };
/** Dots that follow the craft, this many milliseconds apart. */
const TRAIL = 22, GAP = 110;
/** The Great Red Spot in jupiter.webp, from the planet's middle. */
const SPOT = { x: -44, y: 32, edge: -72 };

/** Places the craft by Kepler's law, so it races past the planet and drifts far out. */
function flightPath(): Keyframe[] {
  return Array.from({ length: 73 }, (_, i) => {
    const mean = Math.PI + (i / 72) * 2 * Math.PI;
    let angle = mean;
    for (let n = 0; n < 12; n++) angle -= (angle - E * Math.sin(angle) - mean) / (1 - E * Math.cos(angle));
    const x = A * (Math.cos(angle) - E);
    const y = B * Math.sin(angle);
    return { transform: `translate(${(x * Math.cos(TILTED) - y * Math.sin(TILTED)).toFixed(1)}px, ${(x * Math.sin(TILTED) + y * Math.cos(TILTED)).toFixed(1)}px)` };
  });
}

/** Jupiter with its storm, its four big moons at their true relative speeds, and Juno's flight past it. */
export const OrbitChart = memo(function OrbitChart() {
  const craft = useRef<HTMLDivElement>(null);
  const trail = useRef<(HTMLDivElement | null)[]>([]);

  useEffect(() => {
    const path = flightPath(), still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const flights = [craft.current!, ...trail.current].map((dot, i) => {
      // Everyone starts a third of the way round, and the trail a little behind.
      const flight = dot!.animate(path, { duration: LAP, iterations: Infinity, delay: i * GAP - LAP * 0.3 });
      if (still) flight.pause();
      return flight;
    });
    return () => flights.forEach((f) => f.cancel());
  }, []);

  return (
    <div className="chart" aria-hidden>
      <svg className="fade pointer-events-none" width="2400" height="2000" viewBox="-1200 -1000 2400 2000" style={{ left: -1200, top: -1000 }}>
        <g stroke="var(--color-rule)" fill="none">
          <path d="M-1200 0H1200M0-1000V1000" />
          <path strokeDasharray="7 7" d="M-900 703L900-703" />
        </g>
        <g stroke="var(--color-rule)" fill="none" strokeDasharray="3 3">
          {MOONS.map((m) => <circle key={m.name} r={m.width / 2} />)}
        </g>
        <defs>
          <linearGradient id="flight" gradientUnits="userSpaceOnUse" x1={-A * (1 + E)} x2={A * (1 - E)} y1="0" y2="0">
            <stop offset="0" stopColor="var(--color-red)" stopOpacity=".28" />
            <stop offset="1" stopColor="var(--color-red)" />
          </linearGradient>
        </defs>
        <g transform={`rotate(${TILT})`} fill="none">
          <ellipse className="draw" pathLength={1} cx={-A * E} rx={A} ry={B} stroke="url(#flight)" strokeWidth="1.3" />
          <path d={`M${-A * E - A - 7} 0h14`} stroke="var(--color-red)" strokeWidth="1.3" />
        </g>
        <g stroke="var(--color-ink)">
          {[-560, -420, -280, 280, 420].map((n) => <path key={n} d={`M${n - 5} -210h10M${n} -215v10`} />)}
        </g>
      </svg>
      {MOONS.map((m) => (
        <div key={m.name} className="moon" style={{
          width: m.dot, height: m.dot, left: -m.dot / 2, top: -m.dot / 2, ["--r" as string]: `${-m.width / 2}px`,
          animationDuration: `${m.days * SECONDS_PER_DAY}s`, animationDelay: `${-m.start * m.days * SECONDS_PER_DAY}s`,
        }} />
      ))}
      <img src={jupiter} alt="" width={PLANET} height={PLANET} className="rise max-w-none" style={{ left: -PLANET / 2, top: -PLANET / 2 }} />
      <svg className="fade pointer-events-none max-md:hidden" width="200" height="20" viewBox="-220 0 200 20" style={{ left: -220, top: SPOT.y - 10, animationDelay: ".9s" }}>
        <path d={`M-212 10H${SPOT.edge}`} stroke="var(--color-red)" strokeWidth="1.3" />
      </svg>
      <span className="note fade whitespace-nowrap max-md:hidden" style={{ left: -218, top: SPOT.y - 8, transform: "translateX(-100%)", animationDelay: ".9s" }}>Great Red Spot</span>
      <span className="note fade whitespace-nowrap max-[1500px]:hidden" style={{ left: FAR.x + 14, top: FAR.y - 20, animationDelay: "1.1s" }}>Juno 33 d</span>
      {MOONS.map((m, i) => (
        <span key={m.name} className="note fade whitespace-nowrap px-1 max-md:hidden" style={{
          left: (m.width / 2) * Math.cos(1.66) - 4, top: (m.width / 2) * Math.sin(1.66) - 17, transform: "translateX(-100%)", animationDelay: `${0.5 + i * 0.12}s`,
        }}>{m.name} {m.days} d</span>
      ))}
      {Array.from({ length: TRAIL }, (_, i) => {
        const size = 4.5 - (i / TRAIL) * 3;
        return <div key={i} ref={(el) => { trail.current[i] = el; }} className="craft" style={{ width: size, height: size, margin: -size / 2, opacity: 0.75 * (1 - i / TRAIL) }} />;
      })}
      <div ref={craft} className="craft" />
    </div>
  );
});
