import type { MouseEvent } from "react";
import { formatChatListTime } from "../lib/time";
import type { Chat } from "../lib/types";
import { CloseGlyph, PlusGlyph, Star } from "./Glyphs";

interface HistoryPanelProps {
  open: boolean;
  width: number;
  chats: Chat[];
  activeId: string | null;
  onResize: (e: MouseEvent) => void;
  onClose: () => void;
  onNew: () => void;
  onSelect: (id: string) => void;
  onFavorite: (id: string, e: MouseEvent) => void;
  onDelete: (id: string, e: MouseEvent) => void;
}

export function HistoryPanel({ open, width, chats, activeId, onResize, onClose, onNew, onSelect, onFavorite, onDelete }: HistoryPanelProps) {
  const pick = (action: () => void) => () => { action(); onClose(); };
  return (
    <>
      <div onClick={onClose} className={`absolute inset-0 z-20 bg-scrim/60 backdrop-blur-[4px] transition-[opacity,visibility] duration-300 ${open ? "opacity-100" : "invisible opacity-0"}`} />
      <aside inert={!open} style={{ width }} aria-label="Chat history"
        className={`paper absolute inset-y-0 left-0 z-30 flex max-w-[85vw] flex-col border-r border-ink transition-transform duration-300 ease-orbit ${open ? "translate-x-0" : "-translate-x-full"}`}>
        <div className="p-4"><button type="button" onClick={pick(onNew)} className="btn w-full"><PlusGlyph size={15} />New chat</button></div>
        <div className="min-h-0 flex-1 overflow-y-auto pb-4">
          {chats.length === 0 && <p className="px-5 text-[14px] text-ink-3">Your chats will be listed here.</p>}
          {chats.map((chat) => (
            <div key={chat.id} className={`group flex items-center border-l-2 pr-2 transition-colors ${chat.id === activeId ? "border-red bg-sheet" : "border-transparent hover:bg-shade"}`}>
              <button type="button" onClick={(e) => onFavorite(chat.id, e)} aria-label={chat.favorite ? "Remove from favourites" : "Add to favourites"}
                className={`flex h-10 w-9 shrink-0 items-center justify-center hover:text-red focus-visible:opacity-100 group-hover:opacity-100 ${chat.favorite ? "text-red" : "text-ink-3 opacity-0"}`}><Star size={12} /></button>
              <button type="button" onClick={pick(() => onSelect(chat.id))} className="flex h-10 min-w-0 flex-1 items-center gap-2 text-left">
                <span className={`min-w-0 flex-1 truncate text-[14px] ${chat.id === activeId ? "font-semibold" : ""}`}>{chat.title}</span>
                <time dateTime={new Date(chat.createdAt).toISOString()} className="shrink-0 text-[12px] tabular-nums text-ink-3">{formatChatListTime(chat.createdAt)}</time>
              </button>
              <button type="button" onClick={(e) => onDelete(chat.id, e)} aria-label="Delete chat"
                className="flex h-10 w-7 shrink-0 items-center justify-center text-ink-3 opacity-0 hover:text-red focus-visible:opacity-100 group-hover:opacity-100"><CloseGlyph size={13} /></button>
            </div>
          ))}
        </div>
        <div onMouseDown={onResize} role="separator" aria-label="Resize" className="absolute inset-y-0 right-0 w-1.5 cursor-col-resize hover:bg-red" />
      </aside>
    </>
  );
}
