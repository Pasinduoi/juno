"""Web search helper for the Juno sidecar.

Uses DuckDuckGo — no API key required. Results are returned as a
plain-text block that the model can read directly in its context.
"""

from __future__ import annotations

import textwrap
import time
from concurrent.futures import ThreadPoolExecutor, wait

from webpages import PageError, passages, read_page

_MAX_BODY = 400   # characters per result snippet
_MAX_TOTAL = 2000  # hard cap on total returned text
# For the chat, which can't open pages itself.
_READ, _READ_SECONDS = 4, 8  # so many pages at once, and no longer than this
_USE, _PER_PAGE = 3, 2600  # the best of them, and the characters taken from each


def _find(query: str, most: int) -> list[dict]:
    # The original package was renamed; try the new name first,
    # fall back to the old one so both installs work.
    try:
        from ddgs import DDGS  # noqa: PLC0415
    except ImportError:
        from duckduckgo_search import DDGS  # noqa: PLC0415
    return list(DDGS().text(query, max_results=most))


def _as_text(query: str, results: list[dict]) -> str:
    if not results:
        return f'[Web search: "{query}"]\nNo results found.'
    lines: list[str] = [f'[Web search: "{query}"]']
    for i, r in enumerate(results, 1):
        title = r.get("title", "").strip()
        body = r.get("body", "").strip()
        href = r.get("href", "").strip()
        snippet = textwrap.shorten(body, width=_MAX_BODY, placeholder="…")
        lines.append(f"{i}. {title}\n   {snippet}\n   {href}")
    # Hard cap — very long search dumps eat context unnecessarily.
    return "\n\n".join(lines)[:_MAX_TOTAL]


def search_web(query: str, max_results: int = 5) -> str:
    """Search DuckDuckGo and return formatted plain-text results.

    Returns an error string (never raises) so the model can report the
    failure gracefully instead of crashing the generation loop.
    """
    try:
        return _as_text(query, _find(query, max_results))
    except Exception as exc:  # noqa: BLE001
        return f"[Web search failed: {exc}]"


def _read_all(urls: list[str], wanted: str) -> dict[str, str]:
    """The parts that fit the question, from every page that answers in time."""
    def read(url: str) -> str:
        page = read_page(url, 6)
        found = passages(page.text, wanted, _PER_PAGE)
        text = "\n…\n".join(t for _, t in found) or page.text[:_PER_PAGE // 2]
        return f"{page.title}\n{text}".strip()

    pool = ThreadPoolExecutor(max_workers=max(1, len(urls)))
    jobs = {url: pool.submit(read, url) for url in urls}
    stop, got = time.monotonic() + _READ_SECONDS, {}
    waiting = set(jobs.values())
    while waiting and len(got) < _USE and time.monotonic() < stop:
        _, waiting = wait(waiting, timeout=0.2)
        for url, job in jobs.items():
            if url not in got and job.done() and not job.exception() and job.result():
                got[url] = job.result()
    pool.shutdown(wait=False, cancel_futures=True)  # slow sites are left behind
    return got


def search_and_read(query: str, question: str = "") -> str:
    """A search, and what the best pages say about it."""
    try:
        results = _find(query, 6)
    except Exception as exc:  # noqa: BLE001
        return f"[Web search failed: {exc}]"
    urls = list(dict.fromkeys(r["href"] for r in results if r.get("href", "").startswith("http")))[:_READ]
    read = _read_all(urls, f"{query} {question[:300]}")
    pages = [f"From {url}:\n{read[url]}" for url in urls if url in read][:_USE]
    return "\n\n".join([_as_text(query, results), *(["What these pages say:"] if pages else []), *pages])


def read_links(urls: list[str], question: str) -> str:
    """The pages that the user's own message links to."""
    parts = []
    for url in urls[:2]:
        try:
            page = read_page(url, 10)
        except PageError as exc:
            parts.append(f"{url} couldn't be read: {exc}")
            continue
        room = 12_000 // len(urls[:2])
        text = page.text if len(page.text) <= room else page.text[:1500] + "\n…\n" + "\n…\n".join(t for _, t in passages(page.text[1500:], question, room - 1500))
        parts.append(f"From {url}:\n{page.title}\n{text}" + ("\n[Only the parts that fit the question are shown]" if len(page.text) > room else ""))
    return "\n\n".join(parts)
