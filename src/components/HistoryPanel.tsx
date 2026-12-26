import { useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { searchChats, type Found } from "../lib/chatSearch";
import { formatChatListTime } from "../lib/time";
import type { Chat } from "../lib/types";
import { CloseGlyph, PencilGlyph, PlusGlyph, SearchGlyph, Star } from "./Glyphs";

interface HistoryPanelProps {
  open: boolean;
  width: number;
  chats: Chat[];
  activeId: string | null;
  onResize: (e: MouseEvent) => void;
  onClose: () => void;
  onNew: () => void;
  /** With a message, the chat opens there. */
  onSelect: (id: string, message?: string) => void;
  onFavorite: (id: string, e: MouseEvent) => void;
  onDelete: (id: string, e: MouseEvent) => void;
  onRename: (id: string, title: string) => void;
  /** Chats that were just deleted and can still come back. */
  deleted: Chat[];
  onUndoDelete: () => void;
  /** Goes up when the search box should get the cursor. */
  searchNow: number;
}

export function HistoryPanel({ open, width, chats, activeId, onResize, onClose, onNew, onSelect, onFavorite, onDelete, onRename, deleted, onUndoDelete, searchNow }: HistoryPanelProps) {
  const search = useRef<HTMLInputElement>(null);
  useEffect(() => { if (searchNow) { search.current?.focus(); search.current?.select(); } }, [searchNow]);
  const [naming, setNaming] = useState<string | null>(null);
  const name = (chat: Chat, title: string) => {
    setNaming(null);
    if (title.trim() && title.trim() !== chat.title) onRename(chat.id, title.trim().slice(0, 100));
  };
  const [wanted, setWanted] = useState("");
  const pick = (action: () => void) => () => { action(); onClose(); setWanted(""); };
  const found = useMemo<Found[]>(() => (open ? searchChats(chats, wanted) : chats.map((chat) => ({ chat }))), [open, chats, wanted]);
  return (
    <>
      <div onClick={onClose} className={`absolute inset-0 z-20 bg-scrim/60 backdrop-blur-[4px] transition-[opacity,visibility] duration-300 ${open ? "opacity-100" : "invisible opacity-0"}`} />
      <aside inert={!open} style={{ width }} aria-label="Chat history"
        className={`paper absolute inset-y-0 left-0 z-30 flex max-w-[85vw] flex-col border-r border-ink transition-transform duration-300 ease-orbit ${open ? "translate-x-0" : "-translate-x-full"}`}>
        <div className="p-4 pb-3"><button type="button" onClick={pick(onNew)} title="New chat (Ctrl+N)" className="btn w-full"><PlusGlyph size={15} />New chat</button></div>
        <label className="relative mx-4 mb-3 block">
          <SearchGlyph size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-3" />
          <input ref={search} type="search" value={wanted} onChange={(e) => setWanted(e.target.value)} onKeyDown={(e) => { if (e.key === "Escape" && wanted) { e.stopPropagation(); setWanted(""); } }}
            aria-label="Search your chats" title="Search your chats (Ctrl+F)" placeholder="Search your chats" className="field h-10 w-full pl-9 pr-2 text-[14px]" />
        </label>
        <div className="min-h-0 flex-1 overflow-y-auto pb-4">
          {chats.length === 0 && <p className="px-5 text-[14px] text-ink-3">Your chats will be listed here.</p>}
          {chats.length > 0 && found.length === 0 && <p role="status" className="px-5 text-[14px] text-ink-3">No chat has these words.</p>}
          {found.map(({ chat, hit }) => (
            <div key={chat.id} className={`group flex items-center border-l-2 pr-2 transition-colors ${chat.id === activeId ? "border-red bg-sheet" : "border-transparent hover:bg-shade"}`}>
              <button type="button" onClick={(e) => onFavorite(chat.id, e)} aria-label={chat.favorite ? "Remove from favourites" : "Add to favourites"}
                className={`flex h-10 w-9 shrink-0 items-center justify-center hover:text-red focus-visible:opacity-100 group-hover:opacity-100 ${chat.favorite ? "text-red" : "text-ink-3 opacity-0"}`}><Star size={12} /></button>
              {naming === chat.id ? (
                <input autoFocus defaultValue={chat.title} maxLength={100} aria-label="Chat name" onFocus={(e) => e.target.select()} onBlur={(e) => name(chat, e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter") name(chat, e.currentTarget.value); if (e.key === "Escape") { e.stopPropagation(); e.currentTarget.value = chat.title; setNaming(null); } }}
                  className="field my-1 h-8 min-w-0 flex-1 px-2 text-[14px]" />
              ) : (
              <button type="button" onClick={pick(() => onSelect(chat.id, hit?.message))} className="flex min-h-10 min-w-0 flex-1 items-center gap-2 py-1.5 text-left">
                <span className="min-w-0 flex-1">
                  <span className={`block truncate text-[14px] ${chat.id === activeId ? "font-semibold" : ""}`}>{chat.title}</span>
                  {hit && <span className="line-clamp-2 break-words text-[12px] leading-4 text-ink-2">{hit.before}<mark className="bg-transparent font-bold text-red-deep">{hit.word}</mark>{hit.after}</span>}
                </span>
                <time dateTime={new Date(chat.createdAt).toISOString()} className="shrink-0 text-[12px] tabular-nums text-ink-3">{formatChatListTime(chat.createdAt)}</time>
              </button>
              )}
              <button type="button" onClick={() => setNaming(chat.id)} aria-label="Rename chat" title="Rename"
                className="flex h-10 w-7 shrink-0 items-center justify-center text-ink-3 opacity-0 hover:text-red focus-visible:opacity-100 group-hover:opacity-100"><PencilGlyph size={13} /></button>
              <button type="button" onClick={(e) => onDelete(chat.id, e)} aria-label="Delete chat"
                className="flex h-10 w-7 shrink-0 items-center justify-center text-ink-3 opacity-0 hover:text-red focus-visible:opacity-100 group-hover:opacity-100"><CloseGlyph size={13} /></button>
            </div>
          ))}
        </div>
        {deleted.length > 0 && (
          <div role="status" className="rise flex items-center gap-3 border-t border-ink py-3 pl-5 pr-4 text-[14px]">
            <p className="min-w-0 flex-1 truncate">{deleted.length === 1 ? `Deleted “${deleted[0].title}”` : `Deleted ${deleted.length} chats`}</p>
            <button type="button" className="btn shrink-0" onClick={onUndoDelete}>Undo</button>
          </div>
        )}
        <div onMouseDown={onResize} role="separator" aria-label="Resize" className="absolute inset-y-0 right-0 w-1.5 cursor-col-resize hover:bg-red" />
      </aside>
    </>
  );
}
