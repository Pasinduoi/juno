export type MascotState = "idle" | "typing" | "generating" | "alert" | "sleeping" | "demonic";

interface MascotProps {
  state: MascotState;
  title: string;
  size?: number;
}

/** One solar array. Juno has three, a third of a turn apart. */
const Arm = ({ angle }: { angle: number }) => (
  <g transform={`rotate(${angle} 24 24)`}>
    <path className="mascot-line" d="M24 17v-4" strokeWidth="1.6" />
    <rect className="mascot-ink" x="20.2" y="1.5" width="7.6" height="11.5" />
    <path className="mascot-gap" d="M20.2 5.300h7.600M20.200 9.200h7.600" strokeWidth=".9" />
  </g>
);

/**
 * The Juno spacecraft. Like the real one it always spins, and its speed and colour
 * show what the assistant is doing. Styles: "mascot" in index.css.
 */
export function Mascot({ state, title, size = 28 }: MascotProps) {
  return (
    <div className="flex items-center gap-2">
      <div className={`mascot mascot-${state}`} role="img" aria-label={title} title={title}>
        <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden>
          <g className="mascot-spin">
            <Arm angle={0} />
            <Arm angle={120} />
            <Arm angle={240} />
            <path className="mascot-ink" d="M24 16l6.930 4v8L24 32l-6.930-4v-8z" />
            <circle className="mascot-gap" cx="24" cy="24" r="4" fill="none" strokeWidth="1.2" />
            <circle className="mascot-core" cx="24" cy="24" r="1.900" />
          </g>
        </svg>
      </div>
    </div>
  );
}
