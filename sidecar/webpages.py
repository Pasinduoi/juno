"""Reading web pages and PDFs as text, in parts, and finding things in them.

Used by the agent's web_fetch and by the chat's web search. Every address is checked first,
so that a page can't make Juno read this PC's own services or the home network.
"""

from __future__ import annotations

import io
import ipaddress
import re
import socket
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx

PART = 10_000  # characters of a page shown at once
_MAX_PAGE_BYTES, _MAX_PDF_BYTES = 3_000_000, 40_000_000
_MAX_PDF_PAGES, _PDF_SECONDS = 1000, 60
_KEEP, _KEEP_SECONDS = 12, 900  # read pages stay ready, so the next part comes at once
_AROUND = 350  # characters shown before and after what was found


class PageError(Exception):
    pass


def tidy(text: str) -> str:
    text = re.sub(r"[ \t\xa0]+", " ", text)
    return re.sub(r"\s*\n\s*(\n\s*)*", "\n", text).strip()


class _PageText(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "form", "template", "iframe"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "section", "article", "pre", "dt", "dd"}

    def __init__(self, base: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base, self.title = base, ""
        self.parts: list[str] = []
        self.links: list[tuple[str, str]] = []
        self._skip: list[str] = []
        self._in_title = False
        self._href: str | None = None
        self._link_text = ""

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip.append(tag)
        elif tag == "title":
            self._in_title = True
        elif tag == "a" and not self._skip:
            self._href, self._link_text = dict(attrs).get("href"), ""
        if self._skip:
            return
        if tag in self.BLOCK:
            self.parts.append("\n- " if tag == "li" else "\n")
        elif tag in ("td", "th"):  # a table's row stays on one line
            self.parts.append(" | ")

    def handle_endtag(self, tag):
        if tag in self._skip:
            while self._skip and self._skip.pop() != tag:
                pass
        elif tag == "title":
            self._in_title = False
        elif tag == "a" and self._href:
            try:
                url = urljoin(self.base, self._href)
            except ValueError:
                url = ""
            if url.startswith("http") and self._link_text.strip():
                self.links.append((tidy(self._link_text)[:80], url))
            self._href = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)
            if self._href:
                self._link_text += data


def _public(address: str) -> bool:
    return ipaddress.ip_address(address.split("%")[0]).is_global


def check_host(url: str) -> None:
    """Keep Juno away from this PC's own services and the home network."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise PageError("Only http and https pages can be read.")
    try:
        found = socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError, ValueError) as exc:
        raise PageError(f"Couldn't find {parts.hostname}.") from exc
    if not all(_public(item[4][0]) for item in found):
        raise PageError("Addresses on this PC or the local network are off limits.")


@dataclass
class Page:
    url: str
    title: str
    text: str
    links: list[tuple[str, str]] = field(default_factory=list)  # address, words
    cut: bool = False  # there was more than Juno reads
    read: float = field(default_factory=time.monotonic)

    def parts(self) -> list[str]:
        """The text in pieces that end at the end of a line."""
        pieces, at = [], 0
        while at < len(self.text):
            end = at + PART
            if end < len(self.text):
                line = self.text.rfind("\n", at + PART // 2, end)
                end = line + 1 if line > 0 else end
            pieces.append(self.text[at:end])
            at = end
        return pieces or [""]


def pdf_pages(data: bytes, scans: bool = False) -> list[str]:
    """The text of each page. With scans, a PDF without any text is fine too."""
    from pypdf import PdfReader  # noqa: PLC0415 - only when it's needed
    from pypdf.errors import DependencyError, PyPdfError  # noqa: PLC0415
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise PageError("This PDF is locked with a password.")
        pages, stop = [], time.monotonic() + _PDF_SECONDS
        for page in reader.pages:
            if len(pages) >= _MAX_PDF_PAGES or time.monotonic() > stop:
                break
            pages.append(tidy(page.extract_text() or ""))
    except DependencyError as exc:
        raise PageError("This PDF is locked in a way Juno can't open.") from exc
    except (PyPdfError, ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError, OSError) as exc:
        raise PageError("This PDF is damaged and can't be read.") from exc
    if not any(pages) and not (scans and pages):
        raise PageError("This PDF has no text in it. It probably holds scanned pictures.")
    return pages


def number_pages(pages: list[str]) -> str:
    return "\n".join(f"[Page {i}]\n{text}" for i, text in enumerate(pages, 1) if text)


_ready: OrderedDict[str, Page] = OrderedDict()
_lock = threading.Lock()


def read_page(url: str, seconds: float = 20) -> Page:
    asked = url
    with _lock:
        page = _ready.get(asked)
        if page and time.monotonic() - page.read < _KEEP_SECONDS:
            _ready.move_to_end(asked)
            return page
    page = _download(url, seconds)
    with _lock:
        _ready[asked] = page
        while len(_ready) > _KEEP:
            _ready.popitem(last=False)
    return page


def _download(url: str, seconds: float) -> Page:
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "text/html,text/plain,application/pdf,*/*"}
    stop = time.monotonic() + max(seconds, 1) * 3  # a very slow site must not hold a task up
    try:
        with httpx.Client(timeout=seconds, trust_env=False, headers=headers) as client:
            for _ in range(6):
                check_host(url)
                with client.stream("GET", url) as response:
                    stream = response.extensions.get("network_stream")
                    peer = stream.get_extra_info("server_addr") if stream else None
                    if peer and not _public(peer[0]):
                        raise PageError("Addresses on this PC or the local network are off limits.")
                    if response.is_redirect:
                        url = urljoin(url, response.headers["location"])
                        continue
                    if response.status_code in (401, 403, 429):
                        raise PageError("This site doesn't let programs read this page. Leave it, and use another source.")
                    if response.is_error:
                        raise PageError(f"The site answered with error {response.status_code}.")
                    kind = response.headers.get("content-type", "").lower()
                    pdf = "pdf" in kind or ("octet-stream" in kind and urlsplit(url).path.lower().endswith(".pdf"))
                    if kind and not pdf and not re.search(r"text|json|xml", kind):
                        raise PageError(f"This isn't a readable page ({kind.split(';')[0]}).")
                    body, cut, most = bytearray(), False, _MAX_PDF_BYTES if pdf else _MAX_PAGE_BYTES
                    for chunk in response.iter_bytes():
                        body += chunk
                        if len(body) > most or time.monotonic() > stop:
                            cut = True
                            break
                    coding = response.encoding or "utf-8"
                    break
            else:
                raise PageError("The page redirected too many times.")
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise PageError(f"Couldn't open the page: {type(exc).__name__}") from exc

    if pdf:
        if cut:
            raise PageError("This PDF is too big to read.")
        return Page(url, "", number_pages(pdf_pages(bytes(body))))
    text = body.decode(coding, "replace")
    if "html" in kind or text.lstrip()[:1] == "<":
        page = _PageText(url)
        page.feed(text)
        links = dict((u, t) for t, u in page.links if len(u) < 300)
        return Page(url, tidy(page.title), tidy("".join(page.parts)), list(links.items()), cut)
    return Page(url, "", text, cut=cut)


# ── finding ──

_SMALL = set("a an and any are as at be been but by can did do does for from had has have how i in into is it its me my of on or "
             "that the their them there they this to was we were what when where which who why will with you your about tell find".split())


def telling(text: str) -> list[str]:
    """The words of a question that say what it is about, without their endings."""
    words = re.findall(r"[^\W_]+(?:[.,]\d+)*", text.lower())
    return list(dict.fromkeys(_root(w) for w in words if w not in _SMALL and (len(w) > 1 or w.isdigit())))


def _root(word: str) -> str:
    for end in ("ing", "ies", "es", "ed", "s", "y"):
        if word.endswith(end) and len(word) - len(end) >= 4:
            return word[:-len(end)]
    return word


def passages(text: str, wanted: str, room: int, around: int = _AROUND) -> list[tuple[int, str]]:
    """The pieces of a text that fit the question best, in the order of the text."""
    low, phrase, words = text.lower(), " ".join(wanted.lower().split()), telling(wanted)
    size = around * 2
    scores: dict[int, float] = {}
    count = {w: len(re.findall(rf"(?<![^\W_]){re.escape(w)}", low)) for w in words}
    for w in words:
        for hit in re.finditer(rf"(?<![^\W_]){re.escape(w)}", low):
            # Each word counts once for a piece, and a rare word says more than a common one.
            for block in {hit.start() // around, max(0, hit.start() // around - 1)}:
                scores.setdefault(block, 0)
    for block in scores:
        piece = low[block * around:block * around + size]
        scores[block] = sum(1 / count[w] ** 0.5 for w in words if re.search(rf"(?<![^\W_]){re.escape(w)}", piece))
        scores[block] *= sum(w in piece for w in words) / len(words)
        if phrase and phrase in piece:
            scores[block] += 5
    if not words and phrase:
        scores = {at.start() // around: 1.0 for at in re.finditer(re.escape(phrase), low)}

    chosen: list[int] = []
    for block in sorted(scores, key=lambda b: (-scores[b], b)):
        if (len(chosen) + 1) * around > room or scores[block] < max(scores.values()) * 0.15:
            break
        chosen.append(block)
    spans: list[list[int]] = []
    for block in sorted(chosen):
        start, end = block * around, min(len(text), block * around + size)
        if spans and start <= spans[-1][1]:
            spans[-1][1] = end
        else:
            spans.append([start, end])
    found, left = [], room
    for start, end in spans:
        # Whole lines where they are short, otherwise whole words.
        line = text.rfind("\n", max(0, start - 200), start)
        start = line + 1 if line >= 0 or start < 200 else text.find(" ", start) + 1
        stop = text.find("\n", end, end + 200)
        end = stop if stop >= 0 else len(text) if end + 200 >= len(text) else text.rfind(" ", start, end)
        piece = text[start:min(end, start + left)].strip()
        if piece:
            found.append((start, piece))
            left -= len(piece)
        if left <= 0:
            break
    return found


def show(page: Page, find: str = "", part: int = 1) -> tuple[str, list[str]]:
    """What the agent gets to see of a page, and the links in it."""
    pieces = page.parts()
    many = len(pieces) > 1
    head = f"{page.url}\n{page.title}".strip()
    if find.strip():
        starts, at = [], 0
        for piece in pieces:
            starts.append(at)
            at += len(piece)
        found = passages(page.text, find, PART - 2000)
        fits = [(u, t) for u, t in page.links if set(telling(find)) & set(telling(t))][:10]
        if found:
            body = "\n\n".join(f"[In part {sum(s <= at for s in starts)}]\n{text}" for at, text in found)
        else:
            body = f"Nothing on this page has “{find.strip()[:100]}”. Try other words, or read it in parts."
        where = f"[What fits “{find.strip()[:100]}”. The whole page has {len(pieces)} part{'s' if many else ''}; use part to read one.]"
        text = f"{head}\n{where}\n\n{body}"
    else:
        part = min(max(part, 1), len(pieces))
        where = f"[Part {part} of {len(pieces)}. " + (f"Read on with part: {part + 1}, or use find to look for something in the whole page.]" if part < len(pieces) else "This is the end.]") if many else ""
        fits = page.links[:25] if part == 1 else []
        text = "\n".join(t for t in (head, where, "", pieces[part - 1].strip(), where) if t or not where)
        if page.cut and part == len(pieces):
            text += "\n[The page goes on, but is too big to read further.]"
    links = "\n\nLinks:\n" + "\n".join(f"- {t}: {u}" for u, t in fits) if fits else ""
    return text + links, [u for u, _ in fits]
