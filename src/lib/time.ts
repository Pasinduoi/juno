/** Local machine time helpers for UI timestamps and model context. */

export function getLocalTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone;
  } catch {
    return "local";
  }
}

/** Explains the time stamps to the model. It must stay the same from message to message, see stampMessage. */
export function getLocalTimeContext(): string {
  return `Each user message starts with the local date and time it was sent, in square brackets (${getLocalTimezone()}). The newest one is the current time. Use it only when the user asks about dates or times. Never write such a stamp yourself, and do not bring up the calendar otherwise.`;
}

/**
 * Puts the sending time in front of a message for the model.
 * The model only skips text it has already read when that text is exactly the same. A clock in the
 * system prompt changed every minute, so the whole conversation was read again before each reply.
 */
export function stampMessage(content: string, sentAt?: number): string {
  if (!sentAt) return content;
  const time = new Intl.DateTimeFormat(undefined, {
    weekday: "long", year: "numeric", month: "long", day: "numeric", hour: "numeric", minute: "2-digit",
  }).format(sentAt);
  return `[${time}]\n${content}`;
}

/** Minimal timestamp for chat bubbles — time only today, short date otherwise. */
export function formatMessageTime(ts: number, now = new Date()): string {
  const date = new Date(ts);
  const timeFmt = new Intl.DateTimeFormat(undefined, {
    hour: "numeric",
    minute: "2-digit",
  });

  if (date.toDateString() === now.toDateString()) {
    return timeFmt.format(date);
  }

  const dateFmt = new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    ...(date.getFullYear() !== now.getFullYear() ? { year: "numeric" } : {}),
  });

  return `${dateFmt.format(date)} · ${timeFmt.format(date)}`;
}

/** Ultra-compact time for the history sidebar (time today, short date otherwise). */
export function formatChatListTime(ts: number, now = new Date()): string {
  const date = new Date(ts);
  if (date.toDateString() === now.toDateString()) {
    return new Intl.DateTimeFormat(undefined, {
      hour: "numeric",
      minute: "2-digit",
    }).format(date);
  }
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
  }).format(date);
}
