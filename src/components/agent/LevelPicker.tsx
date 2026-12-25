import { LEVELS, type Level } from "../../lib/agent";

export function LevelPicker({ value, onChange }: { value: Level; onChange: (l: Level) => void }) {
  return (
    <div>
      <div role="radiogroup" aria-label="What the agent may do by itself" className="inline-flex border border-ink">
        {(Object.keys(LEVELS) as Level[]).map((level) => (
          <button key={level} type="button" role="radio" aria-checked={value === level} onClick={() => onChange(level)}
            className={`h-8 px-3 text-[13px] font-medium transition-colors ${value === level ? (level === "full" ? "bg-red text-sheet" : "bg-ink text-sheet") : "hover:bg-shade"}`}>
            {LEVELS[level].name}
          </button>
        ))}
      </div>
      <p className="mt-2 max-w-[62ch] text-[13px] leading-snug text-ink-2">{LEVELS[value].about}</p>
    </div>
  );
}
