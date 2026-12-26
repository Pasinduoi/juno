import { useEffect, useState } from "react";
import { copyText } from "../lib/clipboard";
import { CheckGlyph, CopyGlyph } from "./Glyphs";

export function CopyButton({ text, label, className = "" }: { text: () => string; label: string; className?: string }) {
  const [said, setSaid] = useState("");
  useEffect(() => {
    if (!said) return;
    const timer = window.setTimeout(() => setSaid(""), 1600);
    return () => clearTimeout(timer);
  }, [said]);
  return (
    <button type="button" aria-label={said || label} title={said || label} className={className}
      onClick={async () => setSaid((await copyText(text())) ? "Copied" : "Couldn't copy")}>
      {said === "Copied" ? <CheckGlyph size={14} /> : <CopyGlyph size={14} />}
    </button>
  );
}
