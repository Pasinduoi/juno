#!/usr/bin/env python3
"""Draws the paper background: src/assets/paper.webp. Needs numpy and pillow.

    python scripts/make-paper.py [style] [output]

The tile repeats without a seam. Its detail goes down to single pixels, so it must be shown
at its own size: enlarging it is what makes a texture look blurry.
"""

import sys

import numpy as np
from PIL import Image, ImageDraw

SIZE = 1024

# color, tooth (surface relief), grain (single-pixel speckle), cloud (uneven pulp), fibres, laid lines
STYLES = {
    "cotton": dict(color="#edeae1", tooth=2.1, grain=0.9, cloud=0.0, fibres=320, laid=0.0),
    "vellum": dict(color="#ece8df", tooth=0.7, grain=1.1, cloud=0.35, fibres=0, laid=0.0),
    "fibre": dict(color="#ebe7dd", tooth=1.1, grain=0.9, cloud=0.6, fibres=900, laid=0.0),
    # Dark mode's sheet: python scripts/make-paper.py night src/assets/paper-dark.webp
    "night": dict(color="#151412", tooth=1.0, grain=0.7, cloud=0.0, fibres=220, laid=0.0),
    "laid": dict(color="#ece8df", tooth=1.0, grain=0.9, cloud=0.4, fibres=160, laid=1.0),
}


def noise(rng, low: float, high: float) -> np.ndarray:
    """Seamless noise whose features are between `low` and `high` pixels wide, with spread 1."""
    f = np.hypot(np.fft.fftfreq(SIZE)[:, None], np.fft.fftfreq(SIZE)[None])
    width = 1 / np.maximum(f, 1e-6)
    keep = np.exp(-np.clip(np.log(low / width), 0, None) ** 2 * 8 - np.clip(np.log(width / high), 0, None) ** 2 * 8)
    keep[0, 0] = 0
    out = np.fft.ifft2(np.fft.fft2(rng.standard_normal((SIZE, SIZE))) * keep).real
    return out / out.std()


def fibres(rng, count: int) -> np.ndarray:
    """Thin, slightly bent hairs, some lighter and some darker than the sheet."""
    k = 3  # drawn larger and reduced, so the lines are smooth
    total = np.zeros((SIZE, SIZE))
    for sign in (1, -1):
        sheet = Image.new("L", (SIZE * k, SIZE * k), 0)
        draw = ImageDraw.Draw(sheet)
        for _ in range(count // 2):
            x, y = rng.uniform(0, SIZE, 2)
            angle, bend, length = rng.uniform(0, 2 * np.pi), rng.normal(0, 0.05), rng.uniform(7, 26)
            points = []
            for _ in range(int(length)):
                points.append((x, y))
                x, y, angle = x + np.cos(angle), y + np.sin(angle), angle + bend + rng.normal(0, 0.05)
            shade = int(rng.uniform(70, 230))
            for dx in (-SIZE, 0, SIZE):
                for dy in (-SIZE, 0, SIZE):
                    draw.line([((a + dx) * k, (b + dy) * k) for a, b in points], fill=shade, width=2)
        total += sign * np.asarray(sheet.resize((SIZE, SIZE), Image.LANCZOS), float) / 255
    return total


def paper(color: str, tooth: float, grain: float, cloud: float, fibres_: int, laid: float) -> Image.Image:
    rng = np.random.default_rng(4)
    height = 0.75 * noise(rng, 2, 4) + 0.5 * noise(rng, 4, 8)
    # Light from the upper left turns relief into fine highlights and shadows.
    relief = height - np.roll(height, (1, 1), (0, 1))
    tone = tooth * relief / relief.std() + grain * noise(rng, 2, 2.4) + cloud * noise(rng, 90, 400)
    if laid:
        rows = np.cos(2 * np.pi * np.arange(SIZE) / 4)[:, None]
        tone += laid * rows * (1 + 0.35 * noise(rng, 20, 90))
    if fibres_:
        tone += 5.5 * fibres(rng, fibres_)
    base = np.array([int(color[i:i + 2], 16) for i in (1, 3, 5)], float)
    # Shadows are a touch warmer than highlights, as on real paper.
    pixels = base + tone[..., None] * np.array([0.96, 1.0, 1.08])
    pixels += base - pixels.mean((0, 1)) + rng.uniform(-0.5, 0.5, (SIZE, SIZE, 1))
    return Image.fromarray(np.clip(np.round(pixels), 0, 255).astype("uint8"))


if __name__ == "__main__":
    style = sys.argv[1] if len(sys.argv) > 1 else "cotton"
    target = sys.argv[2] if len(sys.argv) > 2 else "src/assets/paper.webp"
    options = dict(STYLES[style])
    options["fibres_"] = options.pop("fibres")
    paper(**options).save(target, lossless=True, method=6)
