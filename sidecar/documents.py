"""Reading the files a user hands to Juno: PDF, Word, Excel, and text or code of any kind.

Word and Excel files are zipped XML, so Python reads them without another package.
"""

from __future__ import annotations

import codecs
import io
import re
import zipfile
from datetime import datetime, timedelta
from pathlib import PurePosixPath
from xml.etree import ElementTree

import pdf_pictures
from webpages import PageError, number_pages, pdf_pages, tidy

_PART = 3000  # characters
_MAX_TEXT_BYTES = 10_000_000
_MAX_UNPACKED = 150_000_000  # a small zip can hold something enormous
_MAX_CELLS = 400_000


def read(name: str, data: bytes, see: bool = False) -> dict:
    """{"unit", "count", "pages", "labels"}: its text in parts. With see, a PDF also gets "pictures",
    a JPEG by page number. Raises PageError, with words for the user."""
    if data.lstrip()[:5] == b"%PDF-" or name.lower().endswith(".pdf"):
        pages = pdf_pages(data, scans=see)
        pictures = pdf_pictures.draw(data, pdf_pictures.worth_seeing(data, pages)) if see else {}
        if not pictures and not any(pages):
            raise PageError("This PDF has no text in it, and Juno couldn't make pictures of its pages.")
        held = _held("page", len(pages), pages, [f"Page {i}" for i in range(1, len(pages) + 1)], empty=bool(pictures))
        return {**held, "pictures": pictures} if pictures else held
    if data[:4] == b"\xd0\xcf\x11\xe0":
        raise PageError("This is an old Office file, or one with a password. Save it as .docx or .xlsx without a password, then try again.")
    if data[:4] == b"PK\x03\x04":
        return _office(data)
    parts = _split(_decode(data))
    return _held("part", len(parts), parts, [f"Part {i}" for i in range(1, len(parts) + 1)])


def whole(held: dict) -> str:
    """All of it, the way the model reads it best."""
    unit = held.get("unit", "page")  # PDFs from before other files could be read have no unit
    if unit == "part":
        return "".join(held["pages"])
    if unit == "page":
        return number_pages(held["pages"])
    return "\n\n".join(f"[{label}]\n{text}" for label, text in zip(held["labels"], held["pages"]))


def _held(unit: str, count: int, pages: list[str], labels: list[str], empty: bool = False) -> dict:
    if not empty and not any(p.strip() for p in pages):
        raise PageError("There is no text in this file.")
    # A file must not look as if it ended early, with the user's words after it.
    pages = [p.replace("[End of the ", "(End of the ") for p in pages]
    return {"unit": unit, "count": count, "pages": pages, "labels": labels}


def _split(text: str) -> list[str]:
    """Pieces that end at the end of a line, and together are the text."""
    parts, at = [], 0
    while at < len(text):
        end = at + _PART
        if end < len(text):
            line = text.rfind("\n", at + _PART // 2, end)
            end = line + 1 if line > 0 else end
        parts.append(text[at:end])
        at = end
    return parts


def _decode(data: bytes) -> str:
    if len(data) > _MAX_TEXT_BYTES:
        raise PageError("This file is too big to read as text. The limit is 10 MB.")
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = data.decode("utf-16", "replace")
    elif b"\0" in data:
        raise PageError("Juno can't read this kind of file. Pictures, PDF, Word, Excel, text and code work.")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", "replace")
    odd = sum(1 for c in text[:20_000] if c < " " and c not in "\t\n\r\f\x1b" or c == "\ufffd")
    if odd > len(text[:20_000]) * 0.02:
        raise PageError("Juno can't read this kind of file. Pictures, PDF, Word, Excel, text and code work.")
    return text.replace("\r\n", "\n").replace("\r", "\n")


# ── Word and Excel ──

def _office(data: bytes) -> dict:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as pack:
            names = set(pack.namelist())
            if sum(i.file_size for i in pack.infolist()) > _MAX_UNPACKED:
                raise PageError("This file is too big to read.")
            if "word/document.xml" in names:
                parts = _split(_word(_xml(pack, "word/document.xml")))
                return _held("part", len(parts), parts, [f"Part {i}" for i in range(1, len(parts) + 1)])
            if "xl/workbook.xml" in names:
                return _excel(pack, names)
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, ValueError, IndexError, OverflowError, RecursionError,
            RuntimeError, NotImplementedError, EOFError, OSError, zipfile.LargeZipFile) as exc:
        raise PageError("This file is damaged or locked and can't be read.") from exc
    raise PageError("Juno can't look inside this kind of file. Unzip it first, or save it as Word, Excel or PDF.")


def _xml(pack: zipfile.ZipFile, name: str) -> ElementTree.Element:
    raw = pack.read(name)
    if b"<!DOCTYPE" in raw[:2000]:  # Office never writes one; it can make a tiny file explode
        raise ValueError("DOCTYPE")
    return ElementTree.fromstring(raw)


def _tag(element: ElementTree.Element) -> str:
    return element.tag.rpartition("}")[2]


def _get(element: ElementTree.Element, name: str) -> str:
    """An attribute, whatever its namespace."""
    return next((v for k, v in element.attrib.items() if k.rpartition("}")[2] == name), "")


def _word(root: ElementTree.Element) -> str:
    return re.sub(r"\n{3,}", "\n\n", "\n".join(_blocks(root))).strip()


def _blocks(element: ElementTree.Element) -> list[str]:
    """Paragraphs, and tables with each row on one line."""
    lines: list[str] = []
    for child in element:
        tag = _tag(child)
        if tag == "p":
            style = next((_get(s, "val") for s in child.iter() if _tag(s) == "pStyle"), "")
            level = re.fullmatch(r"(?i)heading\s?([1-6])", style)
            text = _runs(child).strip()
            if text:
                bullet = any(_tag(s) == "numPr" for s in child.iter())
                lines.append(f"{'#' * int(level[1])} {text}" if level else f"- {text}" if bullet else text)
        elif tag == "tbl":
            for row in (r for r in child if _tag(r) == "tr"):
                lines.append(" | ".join(" ".join(_blocks(cell)) for cell in row if _tag(cell) == "tc"))
            lines.append("")
        elif tag not in ("sectPr", "Fallback"):
            lines += _blocks(child)
    return lines


def _runs(element: ElementTree.Element) -> str:
    text = ""
    for child in element:
        tag = _tag(child)
        if tag == "t":
            text += child.text or ""
        elif tag in ("tab", "br", "cr"):
            text += "\t" if tag == "tab" else "\n"
        elif tag not in ("pPr", "rPr", "Fallback"):  # Fallback repeats a text box for old versions
            text += _runs(child)
    return text


def _excel(pack: zipfile.ZipFile, names: set[str]) -> dict:
    book = _xml(pack, "xl/workbook.xml")
    links = {r.get("Id"): r.get("Target", "") for r in _xml(pack, "xl/_rels/workbook.xml.rels")}
    shared = []
    if "xl/sharedStrings.xml" in names:
        shared = ["".join(t.text or "" for t in _texts(item)) for item in _xml(pack, "xl/sharedStrings.xml")]
    formats = _formats(_xml(pack, "xl/styles.xml")) if "xl/styles.xml" in names else []
    first_day = datetime(1904, 1, 1) if any(_tag(e) == "workbookPr" and e.get("date1904") in ("1", "true") for e in book.iter()) else datetime(1899, 12, 30)
    pages, labels, sheets, left = [], [], 0, _MAX_CELLS
    for sheet in (e for e in book.iter() if _tag(e) == "sheet"):
        target = links.get(_get(sheet, "id"), "")
        path = target.lstrip("/") if target.startswith("/") else str(PurePosixPath("xl", target))
        if path not in names or "worksheets/" not in path:
            continue  # a chart on its own sheet
        sheets += 1
        rows = []
        for row in (e for e in _xml(pack, path).iter() if _tag(e) == "row"):
            cells: list[str] = []
            for cell in (c for c in row if _tag(c) == "c"):
                left -= 1
                column = _column(cell.get("r", ""), len(cells))
                cells += [""] * (min(column, 16_384) - len(cells))
                cells.append(_cell(cell, shared, formats, first_day))
            if left < 0:
                raise PageError("This spreadsheet is too big to read. Copy the part you need into a new one.")
            if any(cells):
                rows.append((row.get("r") or str(len(rows) + 1), " | ".join(cells).rstrip(" |")))
        title = f"Sheet “{sheet.get('name', '')}”" + (" (hidden)" if sheet.get("state", "visible") != "visible" else "")
        at = 0
        while at < len(rows):
            end, size = at, 0
            while end < len(rows) and (end == at or size + len(rows[end][1]) < _PART):
                size += len(rows[end][1]) + 1
                end += 1
            # Every part starts with the first row, which nearly always names the columns.
            lines = ([rows[0][1]] if at else []) + [text for _, text in rows[at:end]]
            pages.append("\n".join(lines))
            labels.append(f"{title}, rows {rows[at][0]} to {rows[end - 1][0]}")
            at = end
    return _held("sheet", sheets, pages, labels)


def _texts(item: ElementTree.Element):
    """The words of a cell, without the reading aids of Japanese text."""
    for child in item:
        if _tag(child) == "t":
            yield child
        elif _tag(child) == "r":
            yield from _texts(child)


def _column(place: str, otherwise: int) -> int:
    letters = re.match(r"[A-Z]{1,3}", place)
    if not letters:
        return otherwise
    n = 0
    for letter in letters[0]:
        n = n * 26 + ord(letter) - 64
    return n - 1


def _formats(styles: ElementTree.Element) -> list[str]:
    """For each cell style: "date", "time", "%" or nothing."""
    own = {e.get("numFmtId"): e.get("formatCode", "") for e in styles.iter() if _tag(e) == "numFmt"}
    kinds = []
    for style in next((e for e in styles if _tag(e) == "cellXfs"), []):
        number = style.get("numFmtId", "0")
        code = re.sub(r'"[^"]*"|\\.|\[(?!h|m|s)[^\]]*\]', "", own.get(number, "").lower()).split(";")[0]
        if number in ("9", "10") or "%" in code:
            kinds.append("%")
        elif number in ("14", "15", "16", "17", "22") or re.search(r"[dy]", code):
            kinds.append("date")
        elif number in ("18", "19", "20", "21", "45", "46", "47") or re.search(r"[hs]", code):
            kinds.append("time")
        else:
            kinds.append("")
    return kinds


def _cell(cell: ElementTree.Element, shared: list[str], formats: list[str], first_day: datetime) -> str:
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        return tidy("".join(t.text or "" for i in cell if _tag(i) == "is" for t in _texts(i))).replace("\n", " ")
    value = next((c.text or "" for c in cell if _tag(c) == "v"), "")
    if not value:
        formula = next((c.text or "" for c in cell if _tag(c) == "f"), "")
        return f"={formula}" if formula else ""  # never worked out by Excel
    if kind == "s":
        return tidy(shared[int(value)]).replace("\n", " ")
    if kind == "b":
        return "TRUE" if value == "1" else "FALSE"
    if kind != "n":
        return tidy(value).replace("\n", " ")
    try:
        number = float(value)
        style = int(cell.get("s", "0"))
        how = formats[style] if style < len(formats) else ""
        if how == "%":
            return f"{number * 100:.10g}%"
        if how in ("date", "time") and number >= 0:
            when = first_day + timedelta(seconds=round(number * 86400))
            if how == "time" and number < 1:
                return when.strftime("%H:%M:%S").removesuffix(":00")
            return when.strftime("%Y-%m-%d" if number == int(number) else "%Y-%m-%d %H:%M")
        return f"{number:.15g}"
    except (ValueError, OverflowError):
        return value
