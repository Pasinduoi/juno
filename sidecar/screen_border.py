"""A thin line of moving light around the screen where the agent is using an app.

Four narrow windows, one for each side. They let every click through, never take the
keyboard and aren't in the taskbar. Drawn here and not in Juno's window, because a
see-through page as big as the screen costs the graphics card far more.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes

THICK = 3  # dots, at normal size
_FRAME = 1 / 30
_LAP = 7.0  # seconds for the light to go around
_COLOUR = (0xEE, 0x54, 0x47)
_LIGHT = (0xFF, 0xB0, 0x8A)
_QUIET = .6  # how solid the line is where the light isn't
_FORGET = 300  # seconds without a step in an app: something went wrong, so don't stay forever


def ring(length: int) -> bytes:
    """The colours along the whole edge of a screen: two lights, each with a tail. BGRA, premultiplied."""
    out = bytearray()
    half = max(1, length // 2)
    for i in range(length):
        near = (i % half) / half  # from the end of the tail to the light
        glow = near ** 4 if near < .97 else near ** 4 * (1 - near) / .03  # no hard front
        solid = _QUIET + (1 - _QUIET) * min(1, glow * 1.4)
        r, g, b = (c + (light - c) * glow for c, light in zip(_COLOUR, _LIGHT))
        out += bytes((int(b * solid), int(g * solid), int(r * solid), int(255 * solid)))
    return bytes(out)


def sides(ring_: bytes, tall: bytes, width: int, height: int, thick: int, at: int) -> tuple[bytes, bytes, bytes, bytes]:
    """The dots of the top, right, bottom and left strip, with the light moved on by `at` dots.
    The rings hold two laps: `ring_` clockwise for the top, `tall` with each dot repeated for the
    right. The bottom and the left run the other way, so those are turned around."""
    total = 2 * (width + height)
    start = (total - at % total) % total

    def across(first: int, count: int) -> bytes:
        first = (start + first) % total
        return ring_[first * 4:(first + count) * 4]

    def down(first: int, count: int) -> bytes:
        first = (start + first) % total
        return tall[first * 4 * thick:(first + count) * 4 * thick]

    def turned(dots: bytes, size: int) -> bytes:
        kind = ctypes.c_uint32 * (len(dots) // 4)
        return bytes(kind(*reversed(kind.from_buffer_copy(dots)))) if size else dots

    return (across(0, width) * thick, down(width, height),
            turned(across(width + height, width), 1) * thick, turned(down(2 * width + height, height), 1))


class _Info(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("all", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


class _Bitmap(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG), ("planes", wintypes.WORD),
                ("bits", wintypes.WORD), ("rest", wintypes.DWORD * 6)]


class _Blend(ctypes.Structure):
    _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("format", ctypes.c_ubyte)]


if os.name == "nt":
    _P, _I = ctypes.c_void_p, ctypes.c_int
    # Own copies of the libraries, so that the types set here don't change those of other files.
    _user, _gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    for _call, _back, _takes in (
            (_user.CreateWindowExW, _P, [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, _I, _I, _I, _I, _P, _P, _P, _P]),
            (_user.DestroyWindow, _I, [_P]), (_user.IsWindow, _I, [_P]), (_user.IsIconic, _I, [_P]), (_user.MonitorFromWindow, _P, [_P, wintypes.DWORD]),
            (_user.GetMonitorInfoW, _I, [_P, ctypes.POINTER(_Info)]), (_user.SetThreadDpiAwarenessContext, _P, [_P]),
            (_user.SetWindowPos, _I, [_P, _P, _I, _I, _I, _I, wintypes.UINT]), (_user.GetDpiForWindow, wintypes.UINT, [_P]),
            (_user.PeekMessageW, _I, [_P, _P, wintypes.UINT, wintypes.UINT, wintypes.UINT]), (_user.DispatchMessageW, _P, [_P]),
            (_user.UpdateLayeredWindow, _I, [_P, _P, _P, _P, _P, _P, wintypes.DWORD, _P, wintypes.DWORD]),
            (_user.SystemParametersInfoW, _I, [wintypes.UINT, wintypes.UINT, _P, wintypes.UINT]),
            (_gdi.CreateCompatibleDC, _P, [_P]), (_gdi.DeleteDC, _I, [_P]), (_gdi.DeleteObject, _I, [_P]), (_gdi.SelectObject, _P, [_P, _P]),
            (_gdi.CreateDIBSection, _P, [_P, _P, wintypes.UINT, ctypes.POINTER(_P), _P, wintypes.DWORD])):
        _call.restype, _call.argtypes = _back, _takes


class _Strip:
    """One side: a window with its own picture."""

    def __init__(self, x: int, y: int, w: int, h: int) -> None:
        self.at, self.size, self.dots = wintypes.POINT(x, y), wintypes.SIZE(w, h), ctypes.c_void_p()
        # On top, clicks go through, never active, not in the taskbar.
        self.window = _user.CreateWindowExW(0x080800A8, "Static", "", 0x80000000, x, y, w, h, None, None, None, None)
        self.dc = _gdi.CreateCompatibleDC(None)
        about = _Bitmap(40, w, -h, 1, 32)
        self.picture = _gdi.CreateDIBSection(self.dc, ctypes.byref(about), 0, ctypes.byref(self.dots), None, 0)
        if not (self.window and self.dc and self.picture):
            self.close()
            raise OSError("no window")
        self.before = _gdi.SelectObject(self.dc, self.picture)
        self.first = True

    def draw(self, dots: bytes) -> None:
        ctypes.memmove(self.dots, dots, min(len(dots), self.size.cx * self.size.cy * 4))
        blend, start = _Blend(0, 0, 255, 1), wintypes.POINT(0, 0)
        _user.UpdateLayeredWindow(self.window, None, ctypes.byref(self.at), ctypes.byref(self.size), self.dc,
                                  ctypes.byref(start), 0, ctypes.byref(blend), 2)
        if self.first:
            self.first = False
            self.raise_()

    def raise_(self) -> None:
        _user.SetWindowPos(self.window, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0053)  # on top, shown, not active

    def close(self) -> None:
        if self.window:
            _user.DestroyWindow(self.window)
        if self.dc:
            if getattr(self, "before", None):
                _gdi.SelectObject(self.dc, self.before)
            _gdi.DeleteDC(self.dc)
        if self.picture:
            _gdi.DeleteObject(self.picture)


class ScreenBorder:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._app = self._until = 0
        self._owner: object = None

    def show(self, app: int, owner: object = None) -> None:
        """Around the screen with this window, until hide()."""
        if os.name != "nt" or not app:
            return
        with self._lock:
            self._app, self._owner, self._until = app, owner, time.monotonic() + _FORGET
            if not self._thread:
                self._thread = threading.Thread(target=self._run, daemon=True)
                self._thread.start()

    def hide(self, owner: object = None) -> None:
        with self._lock:
            if owner is self._owner:
                self._app = 0

    def _run(self) -> None:
        try:
            _user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # real dots
            self._show()
        except Exception as exc:  # noqa: BLE001 - only decoration; the task goes on
            print(f"No border: {type(exc).__name__}", file=sys.stderr)
            with self._lock:
                self._thread = None

    def _show(self) -> None:
        strips: list[_Strip] = []
        place, shape, rings = None, None, (b"", b"")
        began, looked, message = time.monotonic(), 0.0, (ctypes.c_byte * 64)()
        moves = wintypes.BOOL(True)
        _user.SystemParametersInfoW(0x1042, 0, ctypes.byref(moves), 0)  # animations are on in Windows
        try:
            while True:
                now = time.monotonic()
                with self._lock:
                    if not self._app or now > self._until:
                        self._app, self._thread = 0, None
                        return
                    app = self._app
                fresh = now - looked >= .4
                if fresh:
                    looked = now
                    new = self._screen(app) or place  # closed or minimised: stay where it was
                    if new != place:
                        for strip in strips:
                            strip.close()
                        strips, place = [], new
                        x, y, w, h, thick = place
                        if shape != (w, h, thick):
                            one = ring(2 * (w + h))
                            wide = b"".join(one[i:i + 4] * thick for i in range(0, len(one), 4))
                            shape, rings = (w, h, thick), (one * 2, wide * 2)
                        for box in ((x, y, w, thick), (x + w - thick, y, thick, h), (x, y + h - thick, w, thick), (x, y, thick, h)):
                            strips.append(_Strip(*box))
                    elif strips:
                        for strip in strips:
                            strip.raise_()  # another window may have gone on top
                if strips and (moves or strips[0].first):
                    x, y, w, h, thick = place
                    at = int((now - began) / _LAP * 2 * (w + h))
                    for strip, dots in zip(strips, sides(*rings, w, h, thick, at)):
                        strip.draw(dots)
                while _user.PeekMessageW(message, None, 0, 0, 1):
                    _user.DispatchMessageW(message)
                time.sleep(max(.005, _FRAME - (time.monotonic() - now)))
        finally:
            for strip in strips:
                strip.close()

    @staticmethod
    def _screen(app: int) -> tuple[int, int, int, int, int] | None:
        if not _user.IsWindow(app) or _user.IsIconic(app):
            return None
        info = _Info(ctypes.sizeof(_Info))
        if not _user.GetMonitorInfoW(_user.MonitorFromWindow(app, 2), ctypes.byref(info)):
            return None
        r = info.all
        return r.left, r.top, r.right - r.left, r.bottom - r.top, max(THICK, round(THICK * (_user.GetDpiForWindow(app) or 96) / 96))


BORDER = ScreenBorder()
