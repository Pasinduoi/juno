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
const A = 440;
const E = 0.6;
const B = A * Math.sqrt(1 - E * E);
const TILT = -38;

/** Places the craft by Kepler's law, so it races past the planet and drifts far out. */
function flightPath(): Keyframe[] {
  const tilt = (TILT * Math.PI) / 180;
  return Array.from({ length: 73 }, (_, i) => {
    const mean = Math.PI + (i / 72) * 2 * Math.PI;
    let angle = mean;
    for (let n = 0; n < 12; n++) angle -= (angle - E * Math.sin(angle) - mean) / (1 - E * Math.cos(angle));
    const x = A * (Math.cos(angle) - E);
    const y = B * Math.sin(angle);
    return { transform: `translate(${(x * Math.cos(tilt) - y * Math.sin(tilt)).toFixed(1)}px, ${(x * Math.sin(tilt) + y * Math.cos(tilt)).toFixed(1)}px)` };
  });
}

/** Jupiter, its four big moons at their true relative speeds, and Juno. */
export const OrbitChart = memo(function OrbitChart() {
  const craft = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      craft.current!.style.transform = flightPath()[18].transform as string;
      return;
    }
    const flight = craft.current!.animate(flightPath(), { duration: 36_000, iterations: Infinity });
    return () => flight.cancel();
  }, []);

  return (
    <div className="chart" aria-hidden>
      <div className="glow fade" />
      <svg className="fade pointer-events-none" width="2400" height="2000" viewBox="-1200 -1000 2400 2000" style={{ left: -1200, top: -1000 }}>
        <g stroke="var(--color-rule)" fill="none">
          <path d="M-1200 0H1200M0-1000V1000" />
          <path strokeDasharray="7 7" d="M-900 703L900-703" />
        </g>
        <g stroke="var(--color-rule)" fill="none" strokeDasharray="3 3">
          {MOONS.map((m) => <circle key={m.name} r={m.width / 2} />)}
        </g>
        <g transform={`rotate(${TILT})`} fill="none" stroke="var(--color-red)">
          <ellipse className="draw" pathLength={1} cx={-A * E} rx={A} ry={B} strokeWidth="1.6" />
          <path d={`M${-A * E - A - 14} 0h28`} strokeWidth="1.6" />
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
      {MOONS.map((m, i) => (
        <span key={m.name} className="note fade whitespace-nowrap px-1 max-md:hidden" style={{
          left: (m.width / 2) * Math.cos(1.66) - 4, top: (m.width / 2) * Math.sin(1.66) - 17, transform: "translateX(-100%)", animationDelay: `${0.5 + i * 0.12}s`,
        }}>{m.name} {m.days} d</span>
      ))}
      <div ref={craft} className="craft" />
    </div>
  );
});
