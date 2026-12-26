"""Reminders and timers: kept in a file, and called out when they are due."""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta

MOST = 100


def when(minutes: object, at: str, now: float) -> float:
    """The moment that is meant: minutes from now, or a time such as 18:30 or 2026-12-31 09:00."""
    if minutes not in (None, ""):
        seconds = float(minutes) * 60
        if not 1 <= seconds <= 366 * 86400:
            raise ValueError("Give a number of minutes from now, up to a year.")
        return now + seconds
    at = str(at or "").strip().replace("T", " ")
    today = datetime.fromtimestamp(now)
    if re.fullmatch(r"\d{1,2}:\d{2}", at):
        hour, minute = map(int, at.split(":"))
        due = today.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return (due if due > today else due + timedelta(days=1)).timestamp()
    try:
        due = datetime.strptime(at, "%Y-%m-%d %H:%M")
    except ValueError:
        raise ValueError("Give minutes from now, or a time as HH:MM or YYYY-MM-DD HH:MM.") from None
    if due <= today:
        raise ValueError("That time has already passed.")
    return due.timestamp()


def spoken(due: float, now: float) -> str:
    day = datetime.fromtimestamp(due)
    days = (day.date() - datetime.fromtimestamp(now).date()).days
    return ("today" if days == 0 else "tomorrow" if days == 1 else f"on {day:%A} {day.day} {day:%B}") + f" at {day:%H:%M}"


class Reminders:
    def __init__(self, load: Callable[[], list], save: Callable[[list], None]) -> None:
        self._load, self._save = load, save
        self.items: list[dict] = []
        self.tell: Callable[[dict, bool], None] = lambda item, late: None

    def start(self) -> None:
        self.items = [i for i in self._load() if isinstance(i, dict) and {"id", "text", "at"} <= i.keys()]

    def add(self, text: str, minutes: object = None, at: str = "") -> str:
        text = " ".join(str(text or "").split())[:300]
        if not text:
            raise ValueError("Say what the reminder is about.")
        if len(self.items) >= MOST:
            raise ValueError("There are too many reminders. Remove some first.")
        now = time.time()
        due = when(minutes, at, now)
        self.items = sorted([*self.items, {"id": uuid.uuid4().hex[:8], "text": text, "at": due, "rang": False}], key=lambda i: i["at"])
        self._save(self.items)
        return f"Set for {spoken(due, now)}: {text}"

    def list(self) -> str:
        now = time.time()
        return "\n".join(f"{i['id']}: {spoken(i['at'], now)}, {i['text']}" for i in self.items if not i["rang"]) or "There are no reminders."

    def remove(self, id: str) -> str:
        found = next((i for i in self.items if i["id"] == id), None)
        if not found:
            raise ValueError("There is no reminder with that id. List them first.")
        self.items = [i for i in self.items if i["id"] != id]
        self._save(self.items)
        return f"Removed: {found['text']}"

    def ring(self) -> None:
        """Called every second."""
        now = time.time()
        due = [i for i in self.items if not i["rang"] and i["at"] <= now]
        if not due:
            return
        for item in due:
            item["rang"] = True  # it stays in the list until the user closes it
        self._save(self.items)
        for item in due:
            self.tell(item, now - item["at"] > 120)
