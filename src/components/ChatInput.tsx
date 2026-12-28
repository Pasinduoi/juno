import React, { useEffect, useLayoutEffect, useRef } from "react";
import type { VoiceControls } from "../lib/voice";
import { Mascot, type MascotState } from "./Mascot";
import { sizeOf, staging, type Staged } from "../lib/attach";
import { QuoteStrip } from "./Quote";
import { ClipGlyph, CloseGlyph, FileGlyph, GlobeGlyph, MicGlyph, ThinkGlyph } from "./Glyphs";

interface ChatInputProps {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  onStop: () => void;
  disabled: boolean;
  streaming: boolean;
  demonic?: boolean;
  /** Pictures and files for the next message. */
  staged: Staged[];
  onAttach: (files: File[]) => void;
  onDetach: (key: string) => void;
  /** Part of an answer that the next message is about. */
  quote?: string;
  onUnquote: () => void;
  /** Something that went wrong, for the user. */
  notice?: string;
  /** Whether the active model supports vision input. */
  multimodal?: boolean;
  /** Whether internet search is currently enabled. */
  internetEnabled?: boolean;
  /** Toggle internet search on/off. */
  onInternetToggle?: () => void;
  /** Whether the model thinks before it answers. */
  think?: boolean;
  onThinkToggle?: () => void;
  /** Non-null while a web search is executing — the query being searched. */
  searching?: string | null;
  /** Dictation and reading aloud, when installed. */
  voice?: VoiceControls;
}

export const ChatInput: React.FC<ChatInputProps> = ({
  value,
  onChange,
  onSend,
  onStop,
  disabled,
  streaming,
  demonic = false,
  staged,
  onAttach,
  onDetach,
  quote = "",
  onUnquote,
  notice = "",
  multimodal = false,
  internetEnabled = false,
  onInternetToggle,
  think = false,
  onThinkToggle,
  searching = null,
  voice,
}) => {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const boxRef = useRef<HTMLTextAreaElement>(null);

  // Grow with the text, up to about eight lines.
  useLayoutEffect(() => {
    const box = boxRef.current;
    if (!box) return;
    box.style.height = "auto";
    box.style.height = `${Math.min(box.scrollHeight, 200)}px`;
  }, [value]);

  // Dictated words are in the box: put the cursor there, so Enter sends them.
  const voiceState = voice?.state ?? "off";
  const lastVoiceState = useRef(voiceState);
  useEffect(() => {
    if (lastVoiceState.current === "transcribing" && voiceState === "off") boxRef.current?.focus();
    lastVoiceState.current = voiceState;
  }, [voiceState]);

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    onAttach([...(e.target.files ?? [])]);
    e.target.value = ""; // so the same file can be chosen again
  };

  // Excel and Word put a picture beside the words they copy. Then the words are meant.
  const handlePaste = (e: React.ClipboardEvent) => {
    const files = [...e.clipboardData.files];
    if (!files.length || e.clipboardData.types.includes("text/plain")) return;
    e.preventDefault();
    onAttach(files);
  };

  const mascotState: MascotState = demonic
    ? "demonic"
    : streaming
      ? "generating"
      : disabled
        ? "sleeping"
        : value.trim()
          ? "typing"
          : "idle";

  const mascotTitle: Partial<Record<MascotState, string>> = {
    generating: "Thinking",
    sleeping: "Waiting for the model",
    typing: "Listening",
    idle: "Ready",
    demonic: "H E R E T I C",
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      onSend();
    }
  };

  const locked = disabled && !streaming;

  return (
    <div className="relative z-10 px-6 pb-5 pt-2 max-md:px-3">
      <div className="mx-auto max-w-3xl">
        {searching && (
          <p className="rise mb-2 flex items-center gap-2 text-[13px] text-ink-2">
            <span className="orbiter"><i /></span>
            <span className="min-w-0 truncate">Searching the web for <b>{searching}</b></span>
          </p>
        )}
        {voice && (voiceState !== "off" || voice.note) && (
          <p className="rise mb-2 flex items-center gap-3 text-[13px] text-ink-2" role="status">
            {voiceState === "off" ? voice.note : (
              <>
                {voiceState === "listening"
                  ? <span aria-hidden className="voice-level" style={{ ["--level" as string]: voice.level }}><i /><i /><i /><i /><i /></span>
                  : <span className="orbiter"><i /></span>}
                <span>{{ starting: "Turning on the mic", listening: "Listening. Pause or click the mic when you're done", transcribing: "Writing down what you said", speaking: "Reading the answer aloud" }[voiceState]}</span>
                {voiceState === "speaking"
                  ? <button type="button" onClick={voice.hush} className="font-semibold text-ink underline underline-offset-4 hover:text-red">Stop reading</button>
                  : <button type="button" onClick={voice.cancel} className="font-semibold text-ink underline underline-offset-4 hover:text-red">Cancel</button>}
              </>
            )}
          </p>
        )}
        {notice && <p role="alert" className="rise mb-2 text-[13px] text-red-deep">{notice}</p>}
        {quote && <QuoteStrip text={quote} onRemove={onUnquote} />}
        {staged.length > 0 && (
          <ul aria-label="Attached" className="mb-2 flex max-h-44 flex-wrap items-end gap-2 overflow-y-auto pr-2 pt-2">
            {staged.map((s) => s.picture ? (
              <li key={s.key} className="rise relative">
                <img src={s.picture} alt={s.name} title={s.name} className="h-20 w-20 border border-ink object-cover" />
                <button type="button" onClick={() => onDetach(s.key)} aria-label={`Remove ${s.name}`}
                  className="absolute -right-2 -top-2 flex h-6 w-6 items-center justify-center bg-ink text-paper hover:bg-red"><CloseGlyph size={12} /></button>
              </li>
            ) : (
              <li key={s.key} className="rise flex max-w-full items-center gap-2 border border-ink bg-sheet py-1.5 pl-3 pr-1.5 text-[13px]">
                {s.file ? <FileGlyph size={16} className="shrink-0" /> : <span className="orbiter"><i /></span>}
                <span className="min-w-0 max-w-64 truncate font-semibold" title={s.name}>{s.name}</span>
                {(!s.file || sizeOf(s.file)) && <span className="shrink-0 text-ink-3">{s.file ? sizeOf(s.file) : "Reading"}</span>}
                <button type="button" onClick={() => onDetach(s.key)} aria-label={`Remove ${s.name}`} className="flex h-6 w-6 shrink-0 items-center justify-center hover:text-red"><CloseGlyph size={12} /></button>
              </li>
            ))}
          </ul>
        )}

        <div className="flex items-end gap-1 border border-ink-3 bg-sheet p-1.5 transition-colors focus-within:border-ink">
          <div className="flex h-9 items-center px-2"><Mascot state={mascotState} title={mascotTitle[mascotState] ?? ""} /></div>
          <textarea
            ref={boxRef}
            value={value}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={handleKeyDown}
            onPaste={handlePaste}
            id="message-box"
            aria-label="Message"
            placeholder="Message Juno"
            className="min-w-0 flex-1 resize-none bg-transparent px-1 py-1.5 text-[15px] leading-6 text-ink placeholder:text-ink-3 disabled:opacity-50"
            rows={1}
            disabled={locked}
          />
          <input ref={fileInputRef} type="file" multiple className="hidden" onChange={handleFileChange} />
          <button type="button" onClick={() => fileInputRef.current?.click()} disabled={locked} title={multimodal ? "Attach pictures or files. You can also drop or paste them" : "Attach files. You can also drop or paste them"} aria-label="Attach"
            className={`icon-btn ${staged.length ? "text-red" : ""}`}><ClipGlyph /></button>
          {voice && (
            <button type="button" onClick={voiceState === "listening" ? voice.finish : voice.listen} disabled={locked || voiceState === "starting" || voiceState === "transcribing"}
              aria-pressed={voiceState === "listening"} aria-label="Speak" title={voiceState === "listening" ? "Done speaking" : "Speak your message. You can check it before sending"}
              className={`icon-btn ${voiceState === "listening" ? "bg-red text-sheet hover:bg-red-deep hover:text-sheet" : ""}`}><MicGlyph /></button>
          )}
          <button type="button" onClick={onThinkToggle} disabled={locked} aria-pressed={think}
            title={think ? "Juno thinks before it answers. Click for instant answers, with more mistakes" : "Answers straight away, with more mistakes. Click to let Juno think first"} aria-label="Think first"
            className={`icon-btn ${think ? "bg-red text-sheet hover:bg-red-deep hover:text-sheet" : ""}`}><ThinkGlyph /></button>
          <button type="button" onClick={onInternetToggle} disabled={locked} aria-pressed={internetEnabled}
            title={internetEnabled ? "Web search is on" : "Web search is off"} aria-label="Web search"
            className={`icon-btn ${internetEnabled ? "bg-red text-sheet hover:bg-red-deep hover:text-sheet" : ""}`}><GlobeGlyph /></button>
          {streaming ? (
            <button type="button" onClick={onStop} className="btn bg-red border-red">Stop</button>
          ) : (
            <button type="button" onClick={onSend} disabled={disabled || staged.some(staging) || (!value.trim() && !staged.length)} className="btn">Send</button>
          )}
        </div>
      </div>
    </div>
  );
};
