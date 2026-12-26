"""Puts back what a task did to files.

A task keeps a list of its file changes, oldest first. Each is one of:
  {"path", "original"}         written or edited; `original` is a copy, or "" for a new file
  {"path", "moved_from"}       moved or renamed
  {"path", "trashed"}          sent to the Recycle Bin, and when
Going back happens newest first. Nothing is ever lost by it: what it replaces is copied
too, and a file that changed after the task is left alone unless the user insists.
Changes made by commands and in apps aren't in the list.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import time
from pathlib import Path

KEEP_DAYS = 30  # how long copies outlive a deleted task
GONE = "gone"
CHANGED = "It changed again after the task."


def _hash(path: Path) -> str:
    if not path.is_file():
        return GONE
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _same(a: str, b: str) -> bool:
    return os.path.normcase(a) == os.path.normcase(b)


def before_write(changed: list[dict], path: Path, folder: Path) -> None:
    """Copy a file before a task writes to it, unless its own work is all that is there."""
    for entry in reversed(changed):
        if entry.get("undone"):
            continue
        if "original" not in entry:
            break  # files moved in between, so the same name may now be another file
        if _same(entry["path"], str(path)):
            if "after" in entry and entry["after"] != _hash(path):
                break  # the user changed it since the last round
            entry.pop("after", None)
            return
    entry = {"path": str(path), "original": ""}
    if path.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        copy = folder / f"{len(changed):03d}-{path.name}"
        shutil.copy2(path, copy)  # a failed copy blocks the change
        entry["original"] = str(copy)
    changed.append(entry)


def moved(changed: list[dict], source: Path, target: Path) -> None:
    changed.append({"path": str(target), "moved_from": str(source)})


def trashed(changed: list[dict], path: Path) -> None:
    changed.append({"path": str(path), "trashed": time.time()})


def finished(changed: list[dict]) -> None:
    """Note what each file is like when the task ends, to notice later changes by others."""
    later_moves = False
    for entry in reversed(changed):
        if "original" not in entry:
            later_moves = later_moves or not entry.get("undone")
        elif not later_moves and "after" not in entry:
            try:
                entry["after"] = _hash(Path(entry["path"]))
            except OSError:
                pass


def open_changes(changed: list[dict]) -> list[dict]:
    return [c for c in changed if not c.get("undone")]


def _from_bin(path: Path, since: float) -> bool:
    """Take something back out of the Recycle Bin. Windows keeps a small $I file with the
    old place next to each $R file, which holds the contents."""
    best = None
    for owner in Path(path.anchor, "$Recycle.Bin").glob("S-*"):
        try:
            notes = [n for n in owner.iterdir() if n.name.upper().startswith("$I")]
        except OSError:
            continue  # another user's
        for note in notes:
            try:
                data = note.read_bytes()
                version, _, when = struct.unpack_from("<qqq", data)
                name = data[28:] if version == 2 else data[24:]
                old = name.decode("utf-16-le").split("\0")[0]
            except (OSError, struct.error, UnicodeDecodeError):
                continue
            seconds = when / 1e7 - 11644473600  # Windows counts from 1601
            held = note.with_name("$R" + note.name[2:])
            if _same(old, str(path)) and abs(seconds - since) < 120 and held.exists():
                if best is None or abs(seconds - since) < best[0]:
                    best = (abs(seconds - since), note, held)
    if best is None:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(best[2], path)
    best[1].unlink(missing_ok=True)
    return True


def _put_back(entry: dict, folder: Path, force: bool) -> str:
    """Undo one change. Returns why not, or nothing when it worked."""
    path = Path(entry["path"])
    if "moved_from" in entry:
        source = Path(entry["moved_from"])
        if not path.exists():
            return "It isn't there any more."
        if source.exists():
            return "Something else is in its old place now."
        source.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(path, source)
        return ""
    if "trashed" in entry:
        if path.exists():
            return "Something else is in its old place now."
        return "" if _from_bin(path, entry["trashed"]) else "It isn't in the Recycle Bin any more."

    original = Path(entry["original"]) if entry["original"] else None
    if original and not original.is_file():
        return "The copy is gone."
    now = _hash(path)
    if now == (_hash(original) if original else GONE):
        return ""  # already as it was
    if path.is_dir():
        return "There is a folder with that name now."
    if not force and "after" in entry and now != entry["after"]:
        return CHANGED
    if now != GONE:
        folder.mkdir(parents=True, exist_ok=True)
        copy = folder / f"undone-{time.time_ns()}-{path.name}"
        shutil.copy2(path, copy)
        entry["replaced"] = str(copy)
    if original:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Beside the file first, so a full disk or a crash can't leave half a file.
        half = path.with_name(f"{path.name}.juno-undo")
        try:
            shutil.copy2(original, half)
            os.replace(half, path)
        finally:
            half.unlink(missing_ok=True)
    else:
        path.unlink()
    return ""


def undo(changed: list[dict], folder: Path, force: bool = False) -> tuple[int, int]:
    """Undo everything that can be, newest first. Returns how many worked and how many didn't."""
    done = left = 0
    for entry in reversed(changed):
        if entry.get("undone"):
            continue
        try:
            why = _put_back(entry, folder, force)
        except PermissionError:
            why = "Another program has it open, or Windows doesn't allow it."
        except OSError as exc:
            why = f"It didn't work: {exc.strerror or type(exc).__name__}."
        entry.pop("left", None)
        if why:
            entry["left"] = why
            left += 1
        else:
            entry["undone"] = True
            done += 1
    return done, left


# ── after the task is deleted ──

def keep(folder: Path, run: dict) -> None:
    """Remember a deleted task's changes, so they can still be undone for a while."""
    if not run.get("changed"):
        shutil.rmtree(folder, ignore_errors=True)
        return
    folder.mkdir(parents=True, exist_ok=True)
    save_kept(folder, {"id": run["id"], "task": run["task"][:200], "deleted": time.time(), "changed": run["changed"]})


def save_kept(folder: Path, item: dict) -> None:
    half = folder / "task.tmp"
    half.write_text(json.dumps(item, ensure_ascii=False, indent=1), "utf-8")
    os.replace(half, folder / "task.json")


def kept(root: Path) -> dict[str, dict]:
    """Deleted tasks whose files can still be put back, newest first. Old ones are removed."""
    found = {}
    for note in root.glob("*/task.json"):
        try:
            item = json.loads(note.read_text("utf-8"))
            if time.time() - item["deleted"] > KEEP_DAYS * 86400:
                shutil.rmtree(note.parent, ignore_errors=True)
            elif item["id"] == note.parent.name and open_changes(item["changed"]):
                found[item["id"]] = item
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return dict(sorted(found.items(), key=lambda pair: -pair[1]["deleted"]))
