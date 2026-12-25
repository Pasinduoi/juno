import { useCallback, useLayoutEffect, useRef, useState } from "react";

/**
 * Opens a scrolling list at its newest entry and follows new text, until the user scrolls
 * up. Scrolling back to the end follows again. `key` says which list is on screen.
 */
export function useStickToBottom<Box extends HTMLElement>(key: string) {
  const box = useRef<Box>(null);
  const content = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const [away, setAway] = useState(false);

  const jump = useCallback(() => {
    following.current = true;
    setAway(false);
    if (box.current) box.current.scrollTop = box.current.scrollHeight;
  }, []);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el || !content.current) return;
    jump();
    let last = el.scrollTop;

    // Any move up is the user's, however small: following only ever moves down.
    const onScroll = () => {
      const left = el.scrollHeight - el.scrollTop - el.clientHeight;
      if (el.scrollTop < last && left > 1) following.current = false;
      else if (left < 24) following.current = true;
      last = el.scrollTop;
      setAway(!following.current);
    };
    // The wheel turns before the page moves, so new text can't get in between.
    const onWheel = (e: WheelEvent) => {
      if (e.deltaY < 0 && el.scrollTop > 0) following.current = false;
    };
    // Covers new text as well as pictures that load late and window changes.
    const follow = new ResizeObserver(() => {
      if (following.current) el.scrollTop = el.scrollHeight;
    });
    follow.observe(content.current);
    follow.observe(el);
    el.addEventListener("scroll", onScroll, { passive: true });
    el.addEventListener("wheel", onWheel, { passive: true });
    return () => {
      follow.disconnect();
      el.removeEventListener("scroll", onScroll);
      el.removeEventListener("wheel", onWheel);
    };
  }, [key, jump]);

  return { box, content, away, jump };
}
