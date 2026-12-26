"""Files the user drops on a task, and opening the ones a task changed."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import chat_extras
import documents
from agent_policy import HOME, PathError, is_private, resolve
from webpages import PageError

MOST = 200  # dropped at once
_READ = 5  # of more files than this only the names go along
_ROOM = 16_000  # characters; the engine reads about 1,600 a second
_MAX_BYTES = 60_000_000
_PICTURES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}

# What opens with its own app. Everything else could run something, so it is only shown in its folder.
_SAFE = _PICTURES | {
    ".pdf", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".rtf", ".epub", ".html", ".htm",
    ".mp3", ".wav", ".flac", ".m4a", ".ogg", ".mp4", ".mkv", ".mov", ".webm", ".avi", ".heic", ".tif", ".tiff",
}
_WINDOWS = Path(os.environ.get("SystemRoot", r"C:\Windows"))
# These open in Notepad: double-clicking some of them would run them.
_NOTEPAD = {
    ".txt", ".md", ".csv", ".tsv", ".log", ".json", ".xml", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".css", ".svg", ".sql",
    ".py", ".js", ".ts", ".tsx", ".jsx", ".rs", ".go", ".java", ".c", ".h", ".cpp", ".cs", ".php", ".rb", ".sh", ".ps1", ".bat", ".cmd", ".srt", ".tex",
}


def check(raw: list[str] | None) -> list[str]:
    """The dropped paths, made real. The user gave them, but keys and sign-ins never go to the model."""
    paths = []
    for item in raw or []:
        path = resolve(item, HOME)
        if not path.exists():
            raise PathError(f"“{path.name}” isn't there any more.")
        if is_private(path, open_appdata=True):
            raise PathError(f"“{path.name}” may hold passwords, keys or private data, so the agent can't have it.")
        if str(path) not in paths:
            paths.append(str(path))
    if len(paths) > MOST:
        raise PathError(f"Drop the folder instead of more than {MOST} files.")
    return paths


def told(paths: list[str], question: str) -> str:
    """What the agent hears about dropped files: where they are, and what is in a few of them."""
    if not paths:
        return ""
    lines, texts, room = [], [], _ROOM
    files = [Path(p) for p in paths]
    few = sum(f.is_file() for f in files) <= _READ
    for path in files:
        kind = " (folder)" if path.is_dir() else "" if path.exists() else " (not there any more)"
        lines.append(f"- {path}{kind}")
        if not few or not path.is_file() or path.suffix.lower() in _PICTURES:
            continue
        try:
            if path.stat().st_size > _MAX_BYTES:
                continue
            held = {"name": path.name, **documents.read(path.name, path.read_bytes())}
        except (PageError, OSError):
            continue  # its place is enough
        text = documents.whole(held)
        if len(text) <= room:
            texts.append(f"[{chat_extras.about(held)}]\n{text}\n[End of the file]")
            room -= len(text)
        elif room >= 4000:
            texts.append(chat_extras.long(held, question, room).strip())
            room = 0
    return "\n\n".join(["(I dropped these on this task. “This”, “these” and “the file” mean them:\n" + "\n".join(lines) + ")", *texts])


def open_change(data: dict, index: int, show: bool) -> dict:
    """Opens a file that a task changed, or shows it in its folder. Only files on the task's own list."""
    if not 0 <= index < len(data.get("changed", [])):
        raise KeyError(index)
    entry = data["changed"][index]
    path = Path(entry["path"])
    if entry.get("undone") and entry.get("moved_from"):
        path = Path(entry["moved_from"])
    path = resolve(str(path), HOME)
    if not path.exists():
        raise ValueError("It isn't there any more.")
    suffix = path.suffix.lower()
    if path.is_dir() and not show:
        subprocess.Popen([str(_WINDOWS / "explorer.exe"), str(path)])
    elif not show and suffix in _NOTEPAD:
        subprocess.Popen([str(_WINDOWS / "System32" / "notepad.exe"), str(path)])
    elif not show and suffix in _SAFE:
        try:
            os.startfile(path)
        except OSError:  # no app for it
            show = True
    else:
        show = True
    if show:
        # Explorer has its own rules for quotes, so this can't be a list. A path never holds a quote.
        subprocess.Popen(f'"{_WINDOWS / "explorer.exe"}" /select,"{path}"')
    return {"shown": show}
