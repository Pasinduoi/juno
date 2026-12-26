import { filesOf } from "./attach";
import type { Chat, Message } from "./types";

export interface Hit { message: string; before: string; word: string; after: string }
export interface Found { chat: Chat; hit?: Hit }

/** Lower case and without accents, letter for letter, so that places in it are places in the text. */
const plain = (text: string) => Array.from(text, (c) => {
  const bare = c.normalize("NFD")[0].toLowerCase();
  return bare.length === c.length ? bare : c;
}).join("");

const wordsOf = (m: Message) => [m.content, ...filesOf(m).map((f) => f.name)].join("\n");

/** The chats that have every word, in their title or one of their messages, with the newest place. */
export function searchChats(chats: Chat[], wanted: string): Found[] {
  const phrase = plain(wanted.trim());
  const words = phrase.split(/\s+/).filter(Boolean);
  if (!words.length) return chats.map((chat) => ({ chat }));
  const found: Found[] = [];
  for (const chat of chats) {
    const title = plain(chat.title);
    const texts = chat.messages.map((m) => plain(wordsOf(m)));
    if (!words.every((w) => title.includes(w) || texts.some((t) => t.includes(w)))) continue;
    // The message with the exact words, or else with the most of them.
    let best = -1, most = 0;
    texts.forEach((t, i) => {
      const score = t.includes(phrase) ? words.length + 1 : words.filter((w) => t.includes(w)).length;
      if (score && score >= most) { best = i; most = score; }
    });
    if (best < 0) { found.push({ chat }); continue; }
    const message = chat.messages[best];
    const word = texts[best].includes(phrase) ? phrase : words.find((w) => texts[best].includes(w))!;
    const at = texts[best].indexOf(word);
    const text = wordsOf(message);
    const from = Math.max(0, at - 40);
    found.push({ chat, hit: {
      message: message.id, before: (from ? "…" : "") + text.slice(from, at), word: text.slice(at, at + word.length),
      after: text.slice(at + word.length, at + word.length + 80),
    } });
  }
  return found;
}
