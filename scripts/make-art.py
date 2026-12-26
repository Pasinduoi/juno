#!/usr/bin/env python3
"""Draw Juno's artwork: the engraved Jupiter, the light around it, the film grain and the app icon.

The paper background comes from make-paper.py.

    python scripts/make-art.py
    npx tauri icon build/app-icon.png
"""

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
INK, RED, PAPER, LIGHT = (22, 21, 19), (200, 32, 26), (233, 230, 223), (243, 241, 236)
EMBER = (244, 122, 84)
# From faint to fierce, on the night sheet and on bone paper.
NIGHT = [(120, 26, 18), (205, 58, 40), (240, 98, 66), (248, 152, 108), (252, 208, 170), (255, 240, 218)]
DAY = [(236, 150, 110), (232, 104, 66), (218, 62, 40), (200, 32, 26), (168, 22, 16)]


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


def ramp(t, colors):
    """The colour at t (0-1) on an even scale of colours."""
    at = np.linspace(0, 1, len(colors))
    return np.stack([np.interp(t, at, [c[i] for c in colors]) for i in range(3)], -1)


def jupiter(size: int, lines: int, film: bool = False) -> Image.Image:
    """`film` shades it with grain, for the home screen. The icon stays plain."""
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
    phase = np.abs(((band_lat + 0.012 * noise(lon * 14, lat * 20, 5)) / np.pi * lines) % 1 - 0.5) * 2
    ink = phase < tone
    ink |= (np.abs(r2 - 0.995) < 0.006)
    inside = r2 <= 1
    in_spot = (spot < 1) & inside
    rings = np.abs((spot * 7 + 0.5 * np.arctan2(spot_y, spot_x) / np.pi) % 1 - 0.5) * 2
    red = in_spot & (rings < np.clip(0.55 + 0.5 * dark, 0, 0.95))

    out = np.zeros((s, s, 4), np.uint8)
    out[inside] = (*LIGHT, 255)  # solid, so orbits can pass behind
    out[ink & inside & ~in_spot] = (*INK, 255)
    out[red] = (*RED, 255)
    out[..., :3][out[..., 3] == 0] = INK
    if film:
        # Grain as coarse as one pixel on the screen, where the planet is shown at half its size.
        grain = np.kron(specks((s // 4 + 1, s // 4 + 1), 21), np.ones((4, 4)))[:s, :s]
        rgb = out[..., :3].astype(float)
        # Daylight warms and breaks up towards the night side.
        day = np.clip(light * 1.5 + 0.16 * grain, 0, 1)[..., None]
        rgb = INK + (rgb - INK) * day**0.8 * (1 - (1 - day) * np.array([0.0, 0.45, 0.6]))
        # The light of Juno's pass catches the upper right edge.
        edge = np.clip((r2 - 0.62) / 0.38, 0, 1) ** 2.2 * np.clip(0.80 * x - 0.45 * y + 0.12, 0, 1)
        edge = np.clip(edge * (1.05 + 0.5 * grain), 0, 1)[..., None]
        rgb = rgb + (np.array(EMBER) - rgb) * edge * 0.95
        out[..., :3] = np.clip(rgb, 0, 255)
    return Image.fromarray(out).resize((size, size), Image.LANCZOS)


# The orbit as OrbitChart.tsx draws it, with the planet in the middle.
A, E, TILT = 440, 0.6, -38
GLOW = (1500, 1500)


def glow(dark: bool) -> Image.Image:
    """The light along Juno's orbit: fierce where it dives past the planet, gone far out.
    One pixel here is one on the screen, or the grain would blur."""
    w, h = GLOW
    y, x = np.mgrid[0:h, 0:w].astype(float)
    x, y = x - w / 2, y - h / 2
    t = np.radians(TILT)
    x, y = x * np.cos(t) + y * np.sin(t), -x * np.sin(t) + y * np.cos(t)
    r, turn = np.hypot(x, y) + 1e-6, np.arctan2(y, x)
    path = A * (1 - E * E) / (1 + E * np.cos(turn))        # how far out the orbit is in this direction
    off = r - path                                         # pixels outside it
    near = ((1 + np.cos(turn)) / 2)
    # Threads of light that run along the orbit.
    threads = sum(a * np.sin(off / d + p + 1.3 * np.sin(turn * 1.5 + p)) for d, a, p in ((23, .5, 1), (11, .3, 4), (5.2, .22, 2), (2.6, .14, 5)))
    width = 22 + 104 * near**1.5
    outside = np.exp(-np.clip(off, 0, None) / width * 1.25)
    inside = np.exp(-np.clip(-off, 0, None) / (12 + 70 * near))
    light = np.where(off > 0, outside, inside) * (near**3 * 1.02 + 0.10 * near**0.5)
    light *= 1 + 0.75 * threads * np.exp(-np.abs(off) / 150)
    light += 0.15 * near**2 * np.exp(-((r / 400) ** 2))      # a wide haze
    border = np.minimum.reduce([np.mgrid[0:h, 0:w][1], w - 1 - np.mgrid[0:h, 0:w][1], np.mgrid[0:h, 0:w][0], h - 1 - np.mgrid[0:h, 0:w][0]])
    light = np.clip(light, 0, 1.15) * np.clip(border / 200, 0, 1)
    grain = specks((h, w), 33)
    rough = 0.2 if dark else 0.3
    smooth, light = np.clip(light, 0, 1), np.clip(light * (1 + rough * grain) + 0.09 * grain * np.sqrt(np.clip(light, 0, 1)), 0, 1)
    rgb = ramp(light, NIGHT if dark else DAY)
    tint = np.stack([specks((h, w), 40 + i) for i in range(3)], -1)   # colour film grain isn't grey
    rgb = np.clip(rgb + 11 * tint, 0, 255)
    alpha = np.clip((0.45 * smooth + 0.55 * light) * 1.7 if dark else light * 1.25, 0, 1) * 255
    return Image.fromarray(np.dstack([rgb, alpha]).astype(np.uint8))


def grain(size=512) -> Image.Image:
    """Black and white specks over everything on the home screen. The tile has no seam."""
    n = specks((size, size), 7, soft=0.2)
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
    glow(True).save(assets / "glow-dark.webp", quality=62, method=6)
    glow(False).save(assets / "glow.webp", quality=62, method=6)
    grain().save(assets / "grain.webp", lossless=True, method=6)
    icon().save(ROOT / "build" / "app-icon.png")
    print("Wrote jupiter.webp, glow.webp, glow-dark.webp, grain.webp and app-icon.png")
