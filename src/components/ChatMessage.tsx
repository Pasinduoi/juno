import { memo } from "react";
import type { Message } from "../lib/types";
import { formatMessageTime } from "../lib/time";
import { FileGlyph, Star } from "./Glyphs";
import { Markdown } from "./Markdown";

export type GenerationStatus = "generating" | "complete";

interface ChatMessageProps {
  message: Message;
  /** Set on the latest reply while and after it is written. */
  generationStatus?: GenerationStatus;
}

export const ChatMessage = memo(function ChatMessage({ message, generationStatus }: ChatMessageProps) {
  const isUser = message.role === "user";
  const time = typeof message.createdAt === "number" ? formatMessageTime(message.createdAt) : null;

  const stamp = time && (
    <time dateTime={new Date(message.createdAt!).toISOString()} className="note opacity-0 transition-opacity group-hover:opacity-100 [@media(hover:none)]:opacity-100">{time}</time>
  );

  if (isUser) {
    return (
      <div id={`message-${message.id}`} className="group rise flex flex-col items-end gap-1 self-end max-w-[85%]">
        <div className="bg-slab px-4 py-2.5 text-on-slab [--link:var(--color-on-slab)] [&_code]:bg-slab-2! [&_blockquote]:border-on-slab! [&_blockquote]:text-on-slab!">
          {message.image && <img src={message.image} alt="Attached" className="mb-2 max-h-64 max-w-full object-contain" />}
          {message.file && (
            <p className="mb-1 flex items-center gap-2 text-[13px]"><FileGlyph size={16} className="shrink-0" /><span className="min-w-0 truncate font-semibold">{message.file.name}</span>
              <span className="shrink-0 opacity-70">{message.file.pages} page{message.file.pages === 1 ? "" : "s"}</span></p>
          )}
          {message.content && <Markdown text={message.content} />}
        </div>
        {stamp}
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
      {message.content ? <Markdown text={message.content} /> : !message.thoughts && <p className="text-[15px] leading-[1.65] text-ink-3">{writing ? "Thinking" : "No reply"}</p>}
      <div className="mt-1 h-4">{!writing && stamp}</div>
    </div>
  );
});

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
