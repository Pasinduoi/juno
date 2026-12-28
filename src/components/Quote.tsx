import { useEffect, useState } from "react";
import { CloseGlyph } from "./Glyphs";

const LONGEST = 2000;

/** The words that are selected, when all of them are in one of Juno's answers. */
function selected(): { text: string; at: DOMRect } | null {
  const selection = getSelection();
  if (!selection || selection.isCollapsed || !selection.rangeCount) return null;
  const answer = (node: Node | null) => (node instanceof Element ? node : node?.parentElement)?.closest("[data-quotable]");
  const from = answer(selection.anchorNode);
  const text = selection.toString().trim();
  // A triple click ends at the start of what comes after the answer, so only its beginning has to fit.
  if (!from || !text || (answer(selection.focusNode) !== from && !from.textContent?.includes(text.split("\n")[0].trim()))) return null;
  const lines = [...selection.getRangeAt(0).getClientRects()].filter((r) => r.width > 1);
  const at = lines[0];
  return at ? { text: text.length > LONGEST ? `${text.slice(0, LONGEST).trimEnd()}…` : text, at } : null;
}

/** A small button above words you select in an answer, to ask about just those. */
export function QuoteButton({ onQuote }: { onQuote: (text: string) => void }) {
  const [found, setFound] = useState<ReturnType<typeof selected>>(null);
  useEffect(() => {
    let pressed = false;
    const look = () => { if (!pressed) setFound(selected()); };
    const down = (e: PointerEvent) => { if (!(e.target as Element).closest?.("[data-quote-button]")) { pressed = true; setFound(null); } };
    const up = () => { pressed = false; setTimeout(look); };  // the selection is only final after this event
    document.addEventListener("selectionchange", look);
    document.addEventListener("pointerdown", down);
    document.addEventListener("pointerup", up);
    document.addEventListener("pointercancel", up);
    document.addEventListener("scroll", look, true);
    window.addEventListener("resize", look);
    return () => {
      document.removeEventListener("selectionchange", look);
      document.removeEventListener("pointerdown", down);
      document.removeEventListener("pointerup", up);
      document.removeEventListener("pointercancel", up);
      document.removeEventListener("scroll", look, true);
      window.removeEventListener("resize", look);
    };
  }, []);
  if (!found || found.at.bottom < 60 || found.at.top > innerHeight - 90) return null;
  return (
    <button type="button" data-quote-button title="Ask about these words"
      onPointerDown={(e) => e.preventDefault()}  // keeps the words selected
      onClick={() => { onQuote(found.text); getSelection()?.removeAllRanges(); setFound(null); }}
      style={{ left: Math.max(8, Math.min(found.at.left, innerWidth - 90)), top: Math.max(8, found.at.top - 36) }}
      className="fixed z-40 border border-ink bg-ink px-3 py-1 text-[13px] font-semibold text-paper hover:border-red hover:bg-red hover:text-sheet">Quote</button>
  );
}

/** The quoted words above the message box. */
export function QuoteStrip({ text, onRemove }: { text: string; onRemove: () => void }) {
  return (
    <div className="rise mb-2 flex items-start gap-2 border-l-2 border-red bg-sheet py-1.5 pl-3 pr-1.5 text-[13px] leading-5" aria-label="Quote" role="group">
      <p className="line-clamp-2 min-w-0 flex-1 whitespace-pre-line break-words text-ink-2" title={text}>{text}</p>
      <button type="button" onClick={onRemove} aria-label="Remove quote" title="Remove quote" className="flex h-6 w-6 shrink-0 items-center justify-center hover:text-red"><CloseGlyph size={12} /></button>
    </div>
  );
}

/** The quoted words in a message that was sent. */
export function Quoted({ text }: { text: string }) {
  return <p className="mb-2 line-clamp-4 whitespace-pre-line break-words border-l-2 border-current pl-3 text-[13px] leading-5 opacity-70" title={text}>{text}</p>;
}
