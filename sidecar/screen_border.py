"""A soft glow with a faint grid of dots around the screen where the agent is using an app.

It fades inwards, and two lights go around in it slowly.

Four narrow windows, one for each side. They let every click through, never take the
keyboard and aren't in the taskbar. Drawn here and not in Juno's window, because a
see-through page as big as the screen costs the graphics card far more.
"""

from __future__ import annotations

import ctypes
import math
import os
import sys
import threading
import time
from array import array
from contextlib import contextmanager
from ctypes import wintypes

from PIL import Image, ImageChops, ImageDraw, ImageMath

BAND = 72  # dots, at normal size: how far the glow reaches in
_GRID = 12  # from one dot of the grid to the next
_FRAME = 1 / 24
_LAP = 11.0  # seconds for the light to go around
_BREATH = 5.0  # seconds from bright to bright
_COLOUR = (0xEE, 0x54, 0x47)
_LIGHT = (0xFF, 0xB0, 0x8A)
_FORGET = 300  # seconds without a step in an app: something went wrong, so don't stay forever


def light(at: float) -> float:
    """How bright the edge is at this part of the way around (0 to 1), from 0 to 1.
    Two soft lights with long tails, and small waves so that the rest isn't even."""
    near = at * 2 % 1  # from the end of a tail to its light
    head = near ** 3 if near < .9 else .729 * (1 + math.cos((near - .9) / .1 * math.pi)) / 2
    return min(1.0, .2 + .06 * math.sin(at * math.tau * 5) + .05 * math.sin(at * math.tau * 8 + 1) + head)


def textures(total: int, band: int) -> tuple[Image.Image, Image.Image]:
    """The glow, and the brighter one that shows through the dots of the grid. As if the whole edge of
    the screen was one long top side, from its top left corner clockwise. BGRA, premultiplied."""
    columns = max(2, total // 8)  # it changes slowly along the edge, so every eighth column is enough
    bright = [light((x + .5) / columns) for x in range(columns)]
    full = lambda values: Image.frombytes("F", (columns, band), array("f", values).tobytes()).resize((total, band), Image.Resampling.BILINEAR)  # noqa: E731
    tint = full([level * .75 for _ in range(band) for level in bright])
    colours = [tint.point(lambda t, c=c, to=to: t * (to - c) + c).convert("L") for c, to in zip(_COLOUR, _LIGHT)]
    # Without a little noise the fade would have visible steps.
    noise = Image.effect_noise((total, band), 40).convert("F").point(lambda n: n * .008 - .52)
    pictures = []
    for solid, reach, power in ((.6, .9, 2.0), (.95, 1.0, 1.1)):
        fade = []
        for y in range(band):
            for level in bright:
                left = max(0.0, 1 - (y + .5) / (band * reach * (.55 + .45 * level)))
                fade.append(255 * solid * (.22 + .78 * level) * left ** power)
        solid_ = ImageMath.lambda_eval(lambda _: _["max"](_["a"] + _["n"], 0), a=full(fade), n=noise).convert("L")
        r, g, b = (ImageChops.multiply(c, solid_) for c in colours)
        lap = Image.merge("RGBA", (b, g, r, solid_))
        twice = Image.new("RGBA", (2 * total, band))
        twice.paste(lap, (0, 0))
        twice.paste(lap, (total, 0))
        pictures.append(twice)
    return pictures[0], pictures[1]


def grid(width: int, height: int, scale: float) -> Image.Image:
    """Where the dots are. White lets the brighter picture through."""
    pitch, big = max(4, round(_GRID * scale)), 8
    one = Image.new("L", (pitch * big, pitch * big))
    middle, half = pitch * big / 2, 1.2 * scale * big
    ImageDraw.Draw(one).ellipse((middle - half, middle - half, middle + half, middle + half), fill=255)
    one = one.resize((pitch, pitch), Image.Resampling.BOX)
    out = Image.new("L", (width, height))
    for x in range(0, width, pitch):
        out.paste(one, (x, 0))
    row = out.crop((0, 0, width, pitch))
    for y in range(pitch, height, pitch):
        out.paste(row, (0, y))
    return out


class Glow:
    """The pictures of the four sides for a screen of this size."""

    def __init__(self, width: int, height: int, band: int, scale: float) -> None:
        self.width, self.height, self.band, self.total = width, height, band, 2 * (width + height)
        self.longest = max(width, height)
        pair = [p.crop((0, 0, self.total + self.longest, band)) for p in textures(self.total, band)]
        # Turned once for each side, because turning them for every picture takes longer than all the rest.
        way = Image.Transpose
        self.turned = [pair, *([p.transpose(turn) for p in pair] for turn in (way.ROTATE_270, way.ROTATE_180, way.ROTATE_90))]
        dots = grid(width, height, scale)
        self.dots = [dots.crop(box) for box in ((0, 0, width, band), (width - band, 0, width, height),
                                                (0, height - band, width, height), (0, 0, band, height))]
        # A corner is cut diagonally between its two sides. This is the part of the side on the left, at the top.
        self.cut = Image.new("1", (band, band))
        self.cut.putdata([x < y for y in range(band) for x in range(band)])

    def _side(self, number: int, at: int) -> Image.Image:
        """0 top, 1 right, 2 bottom, 3 left, from corner to corner."""
        first = (0, self.width, self.width + self.height, 2 * self.width + self.height)[number]
        long = self.height if number % 2 else self.width
        start = (first - at) % self.total
        if number > 1:  # these run the other way
            start = self.total + self.longest - start - long
        box = (0, start, self.band, start + long) if number % 2 else (start, 0, start + long, self.band)
        glow, bright = (p.crop(box) for p in self.turned[number])
        glow.paste(bright, (0, 0), self.dots[number])
        return glow

    def sides(self, at: int) -> list[Image.Image]:
        """Top and bottom with the corners, right and left without, with the light moved on by `at` dots."""
        top, right, bottom, left = (self._side(n, at) for n in range(4))
        b, w, h = self.band, self.width, self.height
        flip, turn = Image.Transpose.FLIP_LEFT_RIGHT, Image.Transpose.FLIP_TOP_BOTTOM
        top.paste(left.crop((0, 0, b, b)), (0, 0), self.cut)
        top.paste(right.crop((0, 0, b, b)), (w - b, 0), self.cut.transpose(flip))
        bottom.paste(left.crop((0, h - b, b, h)), (0, 0), self.cut.transpose(turn))
        bottom.paste(right.crop((0, h - b, b, h)), (w - b, 0), self.cut.transpose(flip).transpose(turn))
        return [top, right.crop((0, b, b, h - b)), bottom, left.crop((0, b, b, h - b))]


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

    def draw(self, dots: bytes, strong: int = 255) -> None:
        ctypes.memmove(self.dots, dots, min(len(dots), self.size.cx * self.size.cy * 4))
        blend, start = _Blend(0, 0, strong, 1), wintypes.POINT(0, 0)
        _user.UpdateLayeredWindow(self.window, None, ctypes.byref(self.at), ctypes.byref(self.size), self.dc,
                                  ctypes.byref(start), 0, ctypes.byref(blend), 2)
        if self.first:
            self.first = False
            self.raise_()

    def fade(self) -> None:
        """Nothing to see until it is drawn again."""
        blend = _Blend(0, 0, 0, 1)
        _user.UpdateLayeredWindow(self.window, None, None, None, None, None, 0, ctypes.byref(blend), 2)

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


def _size(dpi: int) -> tuple[int, float]:
    scale = max(1.0, (dpi or 96) / 96)
    return round(BAND * scale), scale


class ScreenBorder:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._app = self._until = 0
        self._owner: object = None
        self._away = 0  # how many pictures of the screen are being taken
        self._dark = threading.Event()

    @contextmanager
    def unseen(self):
        """For Juno's own pictures of the screen: the glow goes out for a moment."""
        with self._lock:
            shown = self._thread is not None
            self._away += 1
        try:
            if shown and self._dark.wait(.3):
                time.sleep(.04)  # until the screen has been drawn without it
            yield
        finally:
            with self._lock:
                self._away -= 1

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
        place, shape, glow = None, None, None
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
                        x, y, w, h, band, scale = place
                        if shape != place[2:]:
                            shape, glow = place[2:], Glow(*place[2:])
                        for box in ((x, y, w, band), (x + w - band, y + band, band, h - 2 * band),
                                    (x, y + h - band, w, band), (x, y + band, band, h - 2 * band)):
                            strips.append(_Strip(*box))
                    elif strips:
                        for strip in strips:
                            strip.raise_()  # another window may have gone on top
                away = self._away > 0
                if away and strips and not self._dark.is_set():
                    for strip in strips:
                        strip.fade()
                    self._dark.set()
                elif not away and strips and (moves or strips[0].first or self._dark.is_set()):
                    self._dark.clear()
                    past = now - began
                    strong = round(255 * (.86 + .14 * math.cos(past / _BREATH * math.tau)))
                    for strip, side in zip(strips, glow.sides(int(past / _LAP * glow.total))):
                        strip.draw(side.tobytes(), strong)
                while _user.PeekMessageW(message, None, 0, 0, 1):
                    _user.DispatchMessageW(message)
                time.sleep(max(.005, _FRAME - (time.monotonic() - now)))
        finally:
            self._dark.set()
            for strip in strips:
                strip.close()

    @staticmethod
    def _screen(app: int) -> tuple[int, int, int, int, int, float] | None:
        if not _user.IsWindow(app) or _user.IsIconic(app):
            return None
        info = _Info(ctypes.sizeof(_Info))
        if not _user.GetMonitorInfoW(_user.MonitorFromWindow(app, 2), ctypes.byref(info)):
            return None
        r = info.all
        return r.left, r.top, r.right - r.left, r.bottom - r.top, *_size(_user.GetDpiForWindow(app))


BORDER = ScreenBorder()
