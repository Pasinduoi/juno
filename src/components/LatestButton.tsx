import { DownGlyph } from "./Glyphs";

/** Appears once the user has scrolled up, as a quick way back to the newest text. */
export function LatestButton({ shown, onClick }: { shown: boolean; onClick: () => void }) {
  if (!shown) return null;
  return (
    <button type="button" onClick={onClick} aria-label="Go to the newest text" title="Go to the newest text"
      className="fade absolute bottom-3 left-1/2 z-10 flex h-9 w-9 -translate-x-1/2 items-center justify-center rounded-full border border-ink bg-sheet text-ink transition-colors hover:border-red hover:bg-red hover:text-sheet">
      <DownGlyph size={16} />
    </button>
  );
}
