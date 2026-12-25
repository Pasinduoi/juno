import { useEffect, useRef, useState } from "react";

const CALM_MIN = 14_000;
const CALM_MAX = 32_000;
const JOLT = 620;
const HOLD = 2700;

/** JUNO, drawn for this app: hairlines against heavy stems, with the O as a planet. */
function Juno() {
  return (
    <g fill="currentColor">
      <path d="M20 19h72v3H20zM47 20h20v118c0 34-20 54-52 57v-3c21-4 32-20 32-54z" />
      <circle cx="16" cy="188" r="7" />
      <path d="M108 19h50v3h-50zM212 19h40v3h-40zM122 20h21v102c0 38 15 55 44 55s43-18 43-55V20h3v102c0 41-19 61-51 61-37 0-60-20-60-61z" />
      <path d="M266 19h28l110 152V20h3v182L286 36v143h-3V32zM268 178h34v3h-34zM386 19h38v3h-38z" />
      <path fillRule="evenodd" transform="rotate(-14 526 100)" d="M526 18a84 82 0 100 164 84 82 0 000-164zm0 3a56 79 0 110 158 56 79 0 010-158z" />
    </g>
  );
}

const Heretic = () => (
  <text x="6" y="172" textLength="606" lengthAdjust="spacingAndGlyphs" fontSize="196" fill="var(--color-red)" fontFamily="var(--font-serif)">
    HERETIC
  </text>
);

/** The ring around the O. It is drawn twice: whole behind the letter, then its lower half in front. */
const Ring = () => (
  <path className="draw" pathLength={1} fill="none" stroke="var(--color-red)" strokeWidth="2.5" d="M441.9 153.3A102 56 -24 0 0 610.1 46.7A102 56 -24 0 0 441.9 153.3Z" />
);

/** The logo. Now and then it slips and shows its other name. */
export function Wordmark({ className = "", onHereticChange }: { className?: string; onHereticChange?: (on: boolean) => void }) {
  const [heretic, setHeretic] = useState(false);
  const [jolt, setJolt] = useState(false);
  const report = useRef(onHereticChange);
  useEffect(() => { report.current = onHereticChange; }, [onHereticChange]);

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let timer = 0;
    const flip = (on: boolean, next: () => void, wait: number) => {
      setJolt(true);
      timer = window.setTimeout(() => {
        setHeretic(on);
        report.current?.(on);
        timer = window.setTimeout(() => { setJolt(false); timer = window.setTimeout(next, wait); }, JOLT - 260);
      }, 260);
    };
    const calm = () => CALM_MIN + Math.random() * (CALM_MAX - CALM_MIN);
    const cycle = () => (document.hidden ? (timer = window.setTimeout(cycle, 5000)) : flip(true, () => flip(false, cycle, calm()), HOLD));
    timer = window.setTimeout(cycle, calm());
    return () => { clearTimeout(timer); report.current?.(false); };
  }, []);

  const word = heretic ? <Heretic /> : <Juno />;
  return (
    <div className={`logo ${jolt ? "logo-jolt" : ""} ${className}`} role="img" aria-label="Juno">
      <svg className="logo-main w-full" viewBox="0 0 624 206" aria-hidden>
        <clipPath id="ring-front"><path d="M400 180 640 28v202H400z" /></clipPath>
        {!heretic && <Ring />}
        {word}
        {!heretic && <g clipPath="url(#ring-front)"><Ring /></g>}
        {!heretic && <circle cx="441.9" cy="153.3" r="5.5" fill="var(--color-red)" />}
      </svg>
      {jolt && <svg className="logo-copy w-full" viewBox="0 0 624 206" aria-hidden>{word}</svg>}
    </div>
  );
}
