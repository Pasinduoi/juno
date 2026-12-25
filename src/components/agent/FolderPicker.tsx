import { useState } from "react";
import { pickFolder } from "../../lib/inference";
import { isTauri } from "../../lib/types";
import { CloseGlyph, FolderGlyph, PlusGlyph } from "../Glyphs";

/** The folders the agent may work in. The first one is where it starts. */
export function FolderPicker({ folders, onChange }: { folders: string[]; onChange: (f: string[]) => void }) {
  const [typing, setTyping] = useState<string | null>(null);
  const add = (path: string | null) => {
    if (path?.trim() && !folders.includes(path.trim())) onChange([...folders, path.trim()]);
    setTyping(null);
  };
  return (
    <div className="flex flex-wrap items-center gap-2">
      {folders.map((folder) => (
        <span key={folder} title={folder} className="flex h-8 max-w-full items-center gap-2 border border-rule bg-sheet pl-2 text-[13px]">
          <FolderGlyph size={15} className="shrink-0 text-ink-3" />
          <span className="max-w-56 truncate">{folder.split(/[\\/]/).filter(Boolean).pop()}</span>
          {folders.length > 1 ? (
            <button type="button" aria-label={`Remove ${folder}`} onClick={() => onChange(folders.filter((f) => f !== folder))}
              className="flex h-full w-7 items-center justify-center text-ink-3 hover:text-red"><CloseGlyph size={13} /></button>
          ) : <span className="w-1" />}
        </span>
      ))}
      {typing === null ? (
        <button type="button" onClick={async () => (isTauri() ? add(await pickFolder()) : setTyping(""))}
          className="flex h-8 items-center gap-1.5 px-2 text-[13px] text-ink-2 hover:text-red"><PlusGlyph size={14} />Add folder</button>
      ) : (
        <input autoFocus value={typing} onChange={(e) => setTyping(e.target.value)} onBlur={() => add(typing)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(typing); } if (e.key === "Escape") setTyping(null); }}
          placeholder="C:\folder" aria-label="Folder path" className="field h-8 w-64 px-2 font-mono text-[12px]" />
      )}
    </div>
  );
}
