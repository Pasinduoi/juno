#!/usr/bin/env python3
"""Draw Juno's artwork: the engraved Jupiter and Saturn, the film grain and the app icon.

The paper background comes from make-paper.py.

    python scripts/make-art.py
    npx tauri icon build/app-icon.png
"""

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
INK, RED, PAPER, LIGHT = (22, 21, 19), (200, 32, 26), (233, 230, 223), (243, 241, 236)


def noise(u, v, seed, octaves=4):
    """Smooth, repeatable noise built from sine waves."""
    r, total, weight = np.random.default_rng(seed), 0, 1.0
    for i in range(octaves):
        a, b, c, d = r.uniform(1, 2.6, 2).tolist() + r.uniform(0, 6.28, 2).tolist()
        total = total + weight * np.sin(u * a * 2**i + c + 1.7 * np.sin(v * b * 2**i + d))
        weight *= 0.55
    return total / 2


def specks(shape, seed, soft=0.45):
    """Film grain: every pixel its own, with a little spill to its neighbours. Spread 1."""
    n = np.random.default_rng(seed).standard_normal(shape)
    n = n + soft * (np.roll(n, 1, 0) + np.roll(n, 1, 1) + np.roll(n, (1, 1), (0, 1)))
    return n / n.std()


def jupiter(size: int, lines: int, film: bool = False) -> Image.Image:
    """`film` shades it with grain and makes the red spot a storm that the clouds stream around, for the
    home screen. The icon stays plain."""
    s = size * 2  # drawn at double size, then smoothed down
    y, x = np.mgrid[0:s, 0:s] / (s - 1) * 2 - 1
    x, y = x / 0.985, y / 0.985
    tilt = np.radians(-9)
    x, y = x * np.cos(tilt) - y * np.sin(tilt), x * np.sin(tilt) + y * np.cos(tilt)
    y = y / 0.94  # Jupiter spins so fast that it bulges
    r2 = x**2 + y**2
    z = np.sqrt(np.clip(1 - r2, 0, 1))
    lat = np.arcsin(np.clip(y * np.cos(0.12) + z * np.sin(0.12), -1, 1))
    lon = np.arctan2(x, z)

    swirl = 0.035 * noise(lon * 5, lat * 9, 3) * (0.4 + np.cos(lat) ** 2)
    band_lat = lat + swirl
    # Dark belts at roughly their real latitudes (south is down).
    belts = sum(a * np.exp(-(((band_lat - np.radians(c)) / np.radians(w)) ** 2)) for c, w, a in (
        (-13, 5.5, .85), (-28, 2.6, .4), (-40, 3, .35), (-54, 5, .4), (14, 7, .75), (30, 2.6, .45), (42, 3, .35), (58, 6, .5)))
    texture = 0.16 * noise(lon * 9, lat * 30, 8, 5)

    spot_x, spot_y = (lon + 0.28) / 0.21, (lat - np.radians(23)) / 0.1
    spot = np.sqrt(spot_x**2 + spot_y**2)
    collar = np.exp(-(((spot - 1.25) / 0.2) ** 2))
    belts = belts * (1 - np.exp(-((spot / 1.45) ** 4))) + 0.3 * collar

    light = np.clip(-0.62 * x - 0.38 * y + 0.72 * z, 0, 1)
    dark = np.clip(1.12 - 1.05 * light**0.8, 0, 1)
    tone = np.clip(0.10 + 0.52 * belts + texture + 0.95 * dark**1.5, 0.02, 0.985)

    # Engraving: every line follows a latitude and swells where the tone is darker.
    flow = band_lat + 0.012 * noise(lon * 14, lat * 20, 5)
    if film:
        # Streamlines around an oval: calm close to it, with the wake curling on one side.
        push = np.where(spot > 1, 1 / np.maximum(spot, 1) ** 2, 1)
        calm = np.exp(-((spot / 2.1) ** 4))
        wake = np.exp(-(((spot_x + 2.6) / 1.5) ** 2) - (spot_y / 0.9) ** 2)
        centre = np.radians(23)
        flow = flow * (1 - calm) + lat * calm
        flow = centre + (flow - centre) * (1 - push) + 0.03 * wake * noise(lon * 22, lat * 26, 9, 3)
    phase = np.abs((flow / np.pi * lines) % 1 - 0.5) * 2
    ink = phase < tone
    ink |= (np.abs(r2 - 0.995) < 0.006)
    inside = r2 <= 1
    in_spot = (spot < 1) & inside
    rings = np.abs((spot * 7 + 0.5 * np.arctan2(spot_y, spot_x) / np.pi) % 1 - 0.5) * 2
    red = in_spot & (rings < np.clip(0.55 + 0.5 * dark, 0, 0.95))
    if film:
        # The storm: two arms wind inwards, uneven like the cloud lines, and thin out at its rim.
        turn = np.arctan2(spot_y, spot_x)
        wobble = 0.16 * noise(spot_x * 2.2, spot_y * 2.2, 12, 3)
        arms = np.abs((spot * 3.1 + wobble + turn / np.pi) % 1 - 0.5) * 2
        weight = np.clip(0.80 - 0.42 * spot**3 + 0.10 * noise(spot_x * 3, spot_y * 3, 4, 2), 0.12, 0.95)
        red = in_spot & ((arms < weight) | (spot < 0.2))

    out = np.zeros((s, s, 4), np.uint8)
    out[inside] = (*LIGHT, 255)  # solid, so orbits can pass behind
    out[ink & inside & ~in_spot] = (*INK, 255)
    out[red] = (*RED, 255)
    out[..., :3][out[..., 3] == 0] = INK
    if film:
        # Grain as coarse as one pixel on the screen, where the planet is shown at half its size.
        grain = np.kron(specks((s // 4 + 1, s // 4 + 1), 21), np.ones((4, 4)))[:s, :s]
        rgb = out[..., :3].astype(float)
        # Daylight breaks up towards the night side.
        day = np.clip(light * 1.5 + 0.16 * grain, 0, 1)[..., None]
        rgb = INK + (rgb - INK) * day**0.8
        out[..., :3] = np.clip(rgb, 0, 255)
    return Image.fromarray(out).resize((size, size), Image.LANCZOS)


def saturn(size: int, lines: int, opening: float) -> Image.Image:
    """Calmer than Jupiter: fine, even bands, a six-sided cloud at the pole and the shadow of its rings.
    `opening` is how far the rings are tipped towards us, in radians. Its rings are drawn by the app."""
    s = size * 2
    y, x = np.mgrid[0:s, 0:s] / (s - 1) * 2 - 1
    x, y = x / 0.985, y / 0.985 / 0.92
    r2 = x**2 + y**2
    z = np.sqrt(np.clip(1 - r2, 0, 1))
    up = -y * np.cos(opening) + z * np.sin(opening)  # towards the north pole
    side, out_ = x, z * np.cos(opening) + y * np.sin(opening)
    lat, lon = np.arcsin(np.clip(up, -1, 1)), np.arctan2(side, out_)
    # The hexagon: near the pole the bands follow six straight sides.
    near = np.exp(-(((np.pi / 2 - lat) / 0.42) ** 4))
    corner = np.abs((lon / (np.pi / 3)) % 1 - 0.5) * 2
    band_lat = lat + 0.028 * near * (corner**2 - 0.33) + 0.006 * noise(lon * 4, lat * 12, 3)

    belts = sum(a * np.exp(-(((band_lat - np.radians(c)) / np.radians(w)) ** 2)) for c, w, a in (
        (76, 3, .8), (58, 4, .3), (40, 5, .45), (21, 4, .6), (6, 3, .25), (-14, 5, .5), (-32, 5, .4)))
    light = np.clip(-0.62 * x - 0.38 * y + 0.72 * z, 0, 1)
    dark = np.clip(1.12 - 1.05 * light**0.8, 0, 1)
    shadow = np.exp(-(((lat + 0.20 + 0.05 * np.cos(lon)) / 0.055) ** 4))  # of the rings
    tone = np.clip(0.16 + 0.42 * belts + 0.05 * noise(lon * 7, lat * 40, 8, 4) + 0.95 * dark**1.5 + shadow, 0.02, 0.99)
    phase = np.abs((band_lat / np.pi * lines) % 1 - 0.5) * 2
    ink = (phase < tone) | (np.abs(r2 - 0.995) < 0.006)
    inside = r2 <= 1

    out = np.zeros((s, s, 4), np.uint8)
    out[inside] = (*LIGHT, 255)
    out[ink & inside] = (*INK, 255)
    out[..., :3][out[..., 3] == 0] = INK
    film = np.kron(specks((s // 4 + 1, s // 4 + 1), 23), np.ones((4, 4)))[:s, :s]
    day = np.clip(light * 1.5 + 0.16 * film, 0, 1)[..., None]
    out[..., :3] = np.clip(INK + (out[..., :3].astype(float) - INK) * day**0.8, 0, 255)
    return Image.fromarray(out).resize((size, size), Image.LANCZOS)


def grain(size=512) -> Image.Image:
    """Black and white specks over everything on the home screen. The tile has no seam.
    Specks of one pixel still look coarse where chance puts several together, so these keep apart."""
    f = np.hypot(np.fft.fftfreq(size)[:, None], np.fft.fftfreq(size)[None])
    apart = 1 / (1 + np.exp(-(f - 0.36) / 0.025))  # nothing wider than about 3 pixels
    n = np.random.default_rng(7).standard_normal((size, size))
    for _ in range(12):  # cutting it into specks brings some clumps back, so again and again
        n = np.fft.ifft2(np.fft.fft2(n) * apart).real
        n = np.clip(n / n.std(), -2.55, 2.55)
        n = np.sign(n) * np.clip(np.abs(n), 0.35, None)
    alpha = np.clip(np.abs(n) - 0.35, 0, 2.2) / 2.2 * 255
    v = np.where(n > 0, 255, 0)
    return Image.fromarray(np.dstack([v, v, v, alpha]).astype(np.uint8))


def icon(size=1024) -> Image.Image:
    s = size * 2
    img = Image.new("RGBA", (s, s))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([40, 40, s - 40, s - 40], radius=int(s * 0.2), fill=(*PAPER, 255))
    planet = jupiter(int(s * 0.56), 15)
    c = s // 2

    # Juno's long orbit passes behind the planet on one side and in front on the other.
    orbit = Image.new("RGBA", (s, s))
    d = ImageDraw.Draw(orbit)
    a, b, w = s * 0.455, s * 0.15, int(s * 0.027)
    d.ellipse([c - a, c - b, c + a, c + b], outline=(*RED, 255), width=w)
    back, front = orbit.copy(), orbit.copy()
    ImageDraw.Draw(back).rectangle([0, c, s, s], fill=(0, 0, 0, 0))
    ImageDraw.Draw(front).rectangle([0, 0, s, c - 1], fill=(0, 0, 0, 0))
    turn = lambda im: im.rotate(38, Image.BICUBIC)
    img.alpha_composite(turn(back))
    img.alpha_composite(planet, (c - planet.width // 2, c - planet.height // 2))
    img.alpha_composite(turn(front))
    t = np.radians(38)
    px, py, r = c + a * np.cos(t), c - a * np.sin(t), s * 0.055
    ImageDraw.Draw(img).ellipse([px - r, py - r, px + r, py + r], fill=(*INK, 255))
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    assets = ROOT / "src" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (ROOT / "build").mkdir(exist_ok=True)
    jupiter(600, 46, film=True).save(assets / "jupiter.webp", quality=86, method=6)
    saturn(560, 64, 0.36).save(assets / "saturn.webp", quality=86, method=6)
    grain().save(assets / "grain.webp", lossless=True, method=6)
    icon().save(ROOT / "build" / "app-icon.png")
    print("Wrote jupiter.webp, saturn.webp, grain.webp and app-icon.png")
