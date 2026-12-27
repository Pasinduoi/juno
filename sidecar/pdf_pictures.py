"""Pictures of the pages of a PDF, so that Juno also sees charts, scans and stamps.

Windows can draw PDF pages by itself, so no extra package is needed. Without it, or on another system, Juno only gets the text.
"""

from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

MOST_DRAWN = 12  # pages of one file
_ALL_OF = 3  # pages; a short file is drawn whole
_LONGEST_SIDE = 1280  # small print stays readable
_SECONDS = 30
_BIG_PICTURE = 60_000  # dots; less is a logo
_MANY_LINES = 400  # strokes and curves on one page: a drawing or a chart

# The file and the page numbers go in through the environment, never into the command.
_DRAW = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$tasks = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
$withResult = $tasks | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }
$without = $tasks | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' }
function Wait-Result($work, $type) { $t = $withResult.MakeGenericMethod($type).Invoke($null, @($work)); $t.Wait(); $t.Result }
$file = Wait-Result ([Windows.Storage.StorageFile]::GetFileFromPathAsync((Join-Path $env:JUNO_PDF 'file.pdf'))) ([Windows.Storage.StorageFile])
$pdf = Wait-Result ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
foreach ($n in $env:JUNO_PAGES -split ',') {
  $page = $pdf.GetPage([uint32]$n - 1)
  $size = New-Object Windows.Data.Pdf.PdfPageRenderOptions
  $scale = [double]$env:JUNO_SIDE / [Math]::Max($page.Size.Width, $page.Size.Height)
  $size.DestinationWidth = [uint32][Math]::Max(1, $page.Size.Width * $scale)
  $size.DestinationHeight = [uint32][Math]::Max(1, $page.Size.Height * $scale)
  $memory = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
  $without.Invoke($null, @($page.RenderToStreamAsync($memory, $size))).Wait()
  $from = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($memory.GetInputStreamAt(0))
  $to = [IO.File]::Create((Join-Path $env:JUNO_PDF "$n.png"))
  $from.CopyTo($to); $to.Close(); $page.Dispose()
}
"""


def worth_seeing(data: bytes, texts: list[str]) -> list[int]:
    """The numbers of the pages where a picture tells more than the text, from 1."""
    if len(texts) <= _ALL_OF:
        return list(range(1, len(texts) + 1))
    from pypdf import PdfReader  # noqa: PLC0415 - only when it's needed
    pages = []
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            reader.decrypt("")
        for n, (page, text) in enumerate(zip(reader.pages, texts), 1):
            if len(text) < 40 or _has_picture(page):
                pages.append(n)
                if len(pages) == MOST_DRAWN:
                    break
    except Exception as exc:  # noqa: BLE001 - a strange file still has its text
        print(f"PDF pages not looked at: {type(exc).__name__}", file=sys.stderr)
    return pages


def _has_picture(page) -> bool:
    things = (page.get("/Resources") or {}).get("/XObject") or {}
    for thing in (t.get_object() for t in things.get_object().values()):
        if thing.get("/Subtype") == "/Image" and int(thing.get("/Width", 0)) * int(thing.get("/Height", 0)) >= _BIG_PICTURE:
            return True
    drawn = page.get_contents()
    return drawn is not None and len(re.findall(rb"\s[lc]\s", drawn.get_data())) >= _MANY_LINES


def draw(data: bytes, pages: list[int]) -> dict[int, bytes]:
    """The pages as JPEG. Empty when they can't be drawn."""
    if sys.platform != "win32" or not pages:
        return {}
    from PIL import Image  # noqa: PLC0415
    try:
        with tempfile.TemporaryDirectory(prefix="juno-pdf-", ignore_cleanup_errors=True) as folder:
            Path(folder, "file.pdf").write_bytes(data)
            done = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", _DRAW],
                env={**os.environ, "JUNO_PDF": str(Path(folder).resolve()), "JUNO_PAGES": ",".join(map(str, pages)),
                     "JUNO_SIDE": str(_LONGEST_SIDE)},
                stdin=subprocess.DEVNULL, capture_output=True, timeout=_SECONDS, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if done.returncode:
                print("PDF pages not drawn", file=sys.stderr)
            pictures = {}
            for n in pages:
                path = Path(folder, f"{n}.png")
                if path.exists():
                    out = io.BytesIO()
                    with Image.open(path) as picture:
                        picture.convert("RGB").save(out, "JPEG", quality=88)
                    pictures[n] = out.getvalue()
            return pictures
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"PDF pages not drawn: {type(exc).__name__}", file=sys.stderr)
        return {}
