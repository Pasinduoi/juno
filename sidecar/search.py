"""Web search helper for the Juno sidecar.

Uses DuckDuckGo — no API key required. Results are returned as a
plain-text block that the model can read directly in its context.
"""

from __future__ import annotations

import textwrap

_MAX_BODY = 400   # characters per result snippet
_MAX_TOTAL = 2000  # hard cap on total returned text


def search_web(query: str, max_results: int = 5) -> str:
    """Search DuckDuckGo and return formatted plain-text results.

    Returns an error string (never raises) so the model can report the
    failure gracefully instead of crashing the generation loop.
    """
    try:
        # The original package was renamed; try the new name first,
        # fall back to the old one so both installs work.
        try:
            from ddgs import DDGS  # noqa: PLC0415
        except ImportError:
            from duckduckgo_search import DDGS  # noqa: PLC0415

        results = list(DDGS().text(query, max_results=max_results))
    except Exception as exc:  # noqa: BLE001
        return f"[Web search failed: {exc}]"

    if not results:
        return f'[Web search: "{query}"]\nNo results found.'

    lines: list[str] = [f'[Web search: "{query}"]']
    for i, r in enumerate(results, 1):
        title = r.get("title", "").strip()
        body = r.get("body", "").strip()
        href = r.get("href", "").strip()
        snippet = textwrap.shorten(body, width=_MAX_BODY, placeholder="…")
        lines.append(f"{i}. {title}\n   {snippet}\n   {href}")

    text = "\n\n".join(lines)
    # Hard cap — very long search dumps eat context unnecessarily.
    return text[:_MAX_TOTAL]
