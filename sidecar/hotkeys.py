"""Keys that work in every app, to start talking with Juno and to stop it. Windows only."""

from __future__ import annotations

import ctypes
import re
import sys
import threading
from collections.abc import Callable
from ctypes import wintypes

_MODIFIERS = {"alt": 1, "ctrl": 2, "shift": 4, "win": 8}
_NO_REPEAT = 0x4000
_WM_HOTKEY, _WM_CHANGE = 0x0312, 0x8001
_KEYS = {
    "space": 0x20, "insert": 0x2D, "delete": 0x2E, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "pause": 0x13,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "`": 0xC0, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD, "\\": 0xDC,
    ";": 0xBA, "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF,
    **{f"f{i}": 0x6F + i for i in range(1, 25)}, **{f"num{i}": 0x60 + i for i in range(10)},
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
}


def parse(keys: str) -> tuple[int, int] | None:
    """"ctrl+alt+j" as Windows wants it. None for no key."""
    if not keys:
        return None
    *held, key = keys.lower().split("+")
    if key not in _KEYS or any(m not in _MODIFIERS for m in held) or len(set(held)) != len(held):
        raise ValueError("That key can't be used.")
    if not set(held) - {"shift"} and not re.fullmatch(r"f\d+|pause|insert", key):
        raise ValueError("Add Ctrl, Alt or the Windows key, or you couldn't type with that key any more.")
    return sum(_MODIFIERS[m] for m in held), _KEYS[key]


class Hotkeys:
    def __init__(self) -> None:
        self._wanted: dict[str, tuple[str, Callable[[], None]]] = {}
        self.refused: list[str] = []  # names whose key another app already has
        self._thread = 0
        self._changed = threading.Event()

    def use(self, wanted: dict[str, tuple[str, Callable[[], None]]]) -> None:
        """name -> (keys, what to do). Replaces the ones before."""
        if sys.platform != "win32":
            return
        self._wanted = {name: w for name, w in wanted.items() if parse(w[0])}
        self._changed.clear()
        if self._thread:
            ctypes.windll.user32.PostThreadMessageW(self._thread, _WM_CHANGE, 0, 0)
        else:
            threading.Thread(target=self._run, daemon=True).start()
        self._changed.wait(2)

    def _run(self) -> None:
        user = ctypes.windll.user32
        message = wintypes.MSG()
        user.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # gives this thread a message queue
        self._thread = ctypes.windll.kernel32.GetCurrentThreadId()
        active: list[Callable[[], None]] = []

        def register() -> None:
            for i in range(len(active)):
                user.UnregisterHotKey(None, i + 1)
            active.clear()
            refused = []
            for name, (keys, action) in self._wanted.items():
                held, key = parse(keys)
                if user.RegisterHotKey(None, len(active) + 1, held | _NO_REPEAT, key):
                    active.append(action)
                else:
                    refused.append(name)
            self.refused = refused
            self._changed.set()

        register()
        while user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == _WM_CHANGE:
                register()
            elif message.message == _WM_HOTKEY and 0 < message.wParam <= len(active):
                threading.Thread(target=active[message.wParam - 1], daemon=True).start()
