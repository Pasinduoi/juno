import { memo, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { Message } from "../lib/types";
import { formatMessageTime } from "../lib/time";
import { filesOf, picturesOf, sizeOf } from "../lib/attach";
import { CopyButton } from "./CopyButton";
import { AgainGlyph, FileGlyph, PencilGlyph, Star } from "./Glyphs";
import { Markdown } from "./Markdown";
import { Quoted } from "./Quote";

export type GenerationStatus = "generating" | "complete";

interface ChatMessageProps {
  message: Message;
  /** Set on the latest reply while and after it is written. */
  generationStatus?: GenerationStatus;
  /** Both only when Juno can answer now. */
  onRetry?: () => void;
  onEdit?: (id: string, text: string) => void;
  /** How many messages an edit takes away. */
  after?: number;
}

const SMALL = "flex h-6 w-6 items-center justify-center text-ink-3 transition-opacity hover:text-ink focus-visible:opacity-100";
const ON_HOVER = `${SMALL} opacity-0 group-hover:opacity-100 [@media(hover:none)]:opacity-100`;

export const ChatMessage = memo(function ChatMessage({ message, generationStatus, onRetry, onEdit, after = 0 }: ChatMessageProps) {
  const [editing, setEditing] = useState(false);
  const isUser = message.role === "user";
  const time = typeof message.createdAt === "number" ? formatMessageTime(message.createdAt) : null;

  const stamp = time && (
    <time dateTime={new Date(message.createdAt!).toISOString()} className="note opacity-0 transition-opacity group-hover:opacity-100 [@media(hover:none)]:opacity-100">{time}</time>
  );

  if (isUser) {
    const pictures = picturesOf(message), files = filesOf(message);
    const extras: ReactNode = (
      <>
        {message.quote && <Quoted text={message.quote} />}
        {pictures.length > 0 && (
          <div className="mb-2 flex flex-wrap gap-2">
            {pictures.map((src, i) => <img key={i} src={src} alt={`Attached picture ${i + 1}`} className={`${pictures.length > 1 ? "h-32" : "max-h-64"} max-w-full object-contain`} />)}
          </div>
        )}
        {files.map((f) => (
          <p key={f.id} className="mb-1 flex items-center gap-2 text-[13px]"><FileGlyph size={16} className="shrink-0" /><span className="min-w-0 truncate font-semibold">{f.name}</span>
            <span className="shrink-0 opacity-70">{sizeOf(f)}</span></p>
        ))}
      </>
    );
    if (editing && onEdit) {
      return (
        <div id={`message-${message.id}`} className="w-full max-w-[85%] self-end border border-ink bg-sheet p-3">
          {extras}
          <EditBox text={message.content} after={after} empty={pictures.length + files.length > 0} onCancel={() => setEditing(false)}
            onSend={(text) => { setEditing(false); onEdit(message.id, text); }} />
        </div>
      );
    }
    return (
      <div id={`message-${message.id}`} className="group rise flex flex-col items-end gap-1 self-end max-w-[85%]">
        <div className="max-w-full bg-slab px-4 py-2.5 text-on-slab [--link:var(--color-on-slab)] [&_code]:bg-slab-2! [&_blockquote]:border-on-slab! [&_blockquote]:text-on-slab!">
          {extras}
          {message.content && <Markdown text={message.content} />}
        </div>
        <div className="flex h-6 items-center gap-1">
          {stamp}
          {message.content && <CopyButton label="Copy message" text={() => message.content} className={ON_HOVER} />}
          {onEdit && <button type="button" aria-label="Edit message" title="Edit and ask again" onClick={() => setEditing(true)} className={ON_HOVER}><PencilGlyph size={14} /></button>}
        </div>
      </div>
    );
  }

  const writing = generationStatus === "generating";
  return (
    <div id={`message-${message.id}`} className="group rise relative pl-9 max-md:pl-7">
      <span className="absolute left-0 top-[5px] flex w-4 justify-center">
        {writing ? <span className="orbiter" title="Writing"><i /></span>
          : <Star size={13} className={generationStatus === "complete" ? "stamp text-red" : "text-ink-3"} />}
      </span>
      {(message.thoughts || message.thoughtFor) && <Thoughts message={message} live={writing && !message.content} />}
      {message.content ? <div data-quotable><Markdown text={message.content} /></div> : !message.thoughts && <p className="text-[15px] leading-[1.65] text-ink-3">{writing ? "Thinking" : "No reply"}</p>}
      <div className="-ml-1.5 mt-1 flex h-6 items-center gap-1">
        {!writing && (
          <>
            {message.content && <CopyButton label="Copy answer" text={() => message.content} className={ON_HOVER} />}
            {onRetry && <button type="button" aria-label="Try again" title="Try again" onClick={onRetry} className={`${SMALL} opacity-35 hover:opacity-100`}><AgainGlyph size={12} /></button>}
            <span className="ml-1.5 flex">{stamp}</span>
          </>
        )}
      </div>
    </div>
  );
});

function EditBox({ text, after, empty, onSend, onCancel }: { text: string; after: number; empty: boolean; onSend: (text: string) => void; onCancel: () => void }) {
  const [value, setValue] = useState(text);
  const box = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    box.current!.style.height = "auto";
    box.current!.style.height = `${Math.min(box.current!.scrollHeight, 320)}px`;
  }, [value]);
  useLayoutEffect(() => {
    box.current!.focus();
    box.current!.setSelectionRange(text.length, text.length);
  }, [text]);
  const ready = Boolean(value.trim()) || empty;
  return (
    <>
      <textarea ref={box} rows={1} value={value} aria-label="Edit message" onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") { e.stopPropagation(); onCancel(); }
          if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (ready) onSend(value.trim()); }
        }}
        className="w-full resize-none bg-transparent text-[15px] leading-6 text-ink" />
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <p className="note min-w-0 flex-1">{after > 1 ? "This replaces everything after it" : "This replaces the answer"}</p>
        <button type="button" className="btn btn-line" onClick={onCancel}>Cancel</button>
        <button type="button" className="btn" disabled={!ready} onClick={() => onSend(value.trim())}>Send</button>
      </div>
    </>
  );
}

/** What the model thought before answering: the newest line while it thinks, then all of it on request. */
function Thoughts({ message, live }: { message: Message; live: boolean }) {
  if (live) {
    const latest = message.thoughts?.trim().split("\n").at(-1)?.slice(-160);
    return (
      <div className="mb-2 border-l border-ink-3 pl-3 text-[13px] leading-5 text-ink-2" role="status">
        <b>Thinking</b>
        <p className="h-10 overflow-hidden text-ink-3" aria-hidden>{latest}</p>
      </div>
    );
  }
  const label = message.thoughtFor ? `Thought for ${message.thoughtFor} s` : "Stopped while thinking";
  if (!message.thoughts) return <p className="note mb-2">{label}</p>;
  return (
    <details className="mb-2 text-[13px] text-ink-2">
      <summary className="note cursor-pointer select-none hover:text-ink">{label}</summary>
      <div className="mt-2 max-h-72 overflow-y-auto whitespace-pre-wrap border-l border-ink-3 pl-3 leading-5">{message.thoughts.trim()}</div>
    </details>
  );
}
