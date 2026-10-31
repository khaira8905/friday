"""Orb effects (Phase 28), drawn into the 2x frame by orb_art: layered particle shells, plasma tendrils inside the
core, light glints on spike tips, a heat-shimmer halo, rings that assemble on wake, a wake burst, and the theme's
particle styles. Original procedural work; nothing here is copied from anyone's code or artwork.

Every motion is periodic in t in [0, 1) (integer turns per loop, or a shell of N evenly spaced particles turning by
whole spacings), so the cached loops repeat without a visible seam.
"""
from __future__ import annotations

import colorsys
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

TAU = 2 * math.pi


def hue_shift(rgb: tuple, amount: float) -> tuple:
    r, g, b = (v / 255 for v in rgb[:3])
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    r, g, b = colorsys.hls_to_rgb((h + amount) % 1, l, max(s, 0.6))
    return int(r * 255), int(g * 255), int(b * 255)


def shimmer_halo(S: int, R: float, color, strength: float, t: float, shimmer: float = 1.0) -> Image.Image:
    """A soft glow whose edge wobbles like heat haze (six slow lobes turning once per loop)."""
    c = S / 2
    y, x = np.mgrid[0:S, 0:S].astype(np.float32) - c
    dist = np.sqrt(x * x + y * y)
    ang = np.arctan2(y, x)
    d2 = dist + np.sin(ang * 6 + t * TAU) * R * 0.05 * shimmer + np.sin(ang * 11 - t * TAU * 2) * R * 0.02 * shimmer
    glow = np.clip(1 - (d2 - R) / (R * 1.25), 0, 1) ** 2.0 * (dist > R * 0.75) * strength * 0.6
    rgb = np.broadcast_to(np.array(color, np.float32), (S, S, 3))
    return Image.fromarray(np.dstack([rgb, np.clip(glow, 0, 1)[..., None] * 255]).astype(np.uint8), "RGBA")


def tendrils(S: int, R: float, color, t: float, n: int = 4, energy: float = 1.0) -> Image.Image:
    """Plasma filaments inside the core: Lissajous curves from the centre outwards, blurred into a glow."""
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    c = S / 2
    for k in range(n):
        ph = t * TAU + k * TAU / n
        pts = []
        for j in range(18):
            u = j / 17
            r = R * 0.92 * u
            a = k * TAU / n + math.sin(ph + u * 3.1) * 0.9 + u * 1.4 * math.sin(ph + k)
            pts.append((c + math.cos(a) * r, c + math.sin(a) * r * (0.85 + 0.15 * math.cos(ph))))
        alpha = int(150 * energy * (0.6 + 0.4 * math.sin(ph * 2 + k)))
        d.line(pts, fill=tuple(color[:3]) + (max(0, min(255, alpha)),), width=max(1, S // 90), joint="curve")
    blur = layer.filter(ImageFilter.GaussianBlur(max(1, S // 70)))
    return Image.alpha_composite(blur, layer)


def glint(d: ImageDraw.ImageDraw, x: float, y: float, size: float, color=(255, 255, 255), alpha: float = 1.0) -> None:
    """A four-point lens glint where light catches a spike tip."""
    for k, (dx, dy) in enumerate(((1, 0), (0, 1), (0.6, 0.6), (0.6, -0.6))):
        L = size * (1.0 if k < 2 else 0.45)
        a = int(220 * alpha * (1.0 if k < 2 else 0.6))
        d.line((x - dx * L, y - dy * L, x + dx * L, y + dy * L), fill=tuple(color) + (a,), width=1)
    r = size * 0.18
    d.ellipse((x - r, y - r, x + r, y + r), fill=tuple(color) + (int(255 * alpha),))


SHELLS = ((1.18, 24, 1, 1.0), (1.40, 18, -1, 0.75), (1.66, 12, 1, 0.5))   # radius, count, turn, depth


def particles(d: ImageDraw.ImageDraw, S: int, R: float, t: float, style: str, colors: list, density: float = 1.0,
              holo: bool = False, tilt: float = 0.55) -> None:
    """Three shells on tilted orbits, turning at different speeds; the style sets the particle shape."""
    if density <= 0 or style == "none":
        return
    c = S / 2
    for si, (rr, count, turn, depth) in enumerate(SHELLS):
        n = max(3, int(count * density))
        for j in range(n):
            a = (j / n + turn * t / n * (si + 1)) * TAU          # whole spacings per loop: seamless
            px, py = c + math.cos(a) * R * rr, c + math.sin(a) * R * rr * tilt
            front = math.sin(a) > 0
            col = colors[(j + si) % len(colors)]
            if holo:
                col = hue_shift(col, (j / n + t) % 1)
            al = int(255 * depth * (1.0 if front else 0.45))
            g = S / 95 * (1.4 if front else 0.9) * (1.2 - 0.25 * si)
            if style == "sparks":
                tx, ty = px - math.cos(a + 1.57) * g * 3 * turn, py - math.sin(a + 1.57) * g * 3 * tilt * turn
                d.line((tx, ty, px, py), fill=tuple(col) + (al // 2,), width=1)
                d.ellipse((px - g * 0.7, py - g * 0.7, px + g * 0.7, py + g * 0.7), fill=tuple(col) + (al,))
            elif style == "embers":
                rise = ((t + j / n) % 1) * R * 0.25
                fl = 0.6 + 0.4 * math.sin((t * 3 + j) * TAU)
                d.ellipse((px - g, py - rise - g, px + g, py - rise + g), fill=tuple(col) + (int(al * fl),))
            elif style == "bubbles":
                d.ellipse((px - g * 1.3, py - g * 1.3, px + g * 1.3, py + g * 1.3), outline=tuple(col) + (al,), width=1)
            elif style == "snow":
                d.line((px - g, py, px + g, py), fill=tuple(col) + (al,), width=1)
                d.line((px, py - g, px, py + g), fill=tuple(col) + (al,), width=1)
            elif style == "shards":
                d.polygon([(px, py - g * 1.4), (px + g, py + g), (px - g, py + g * 0.6)], fill=tuple(col) + (al,))
            else:   # dust
                d.ellipse((px - g * 0.6, py - g * 0.6, px + g * 0.6, py + g * 0.6), fill=tuple(col) + (int(al * 0.8),))


def burst(d: ImageDraw.ImageDraw, S: int, R: float, p: float, color) -> None:
    """Wake-up burst: a bright ring racing outwards and fading, with a few rays."""
    c = S / 2
    rr = R * (1.0 + 1.3 * p)
    al = int(255 * (1 - p) ** 1.5)
    d.ellipse((c - rr, c - rr, c + rr, c + rr), outline=tuple(color[:3]) + (al,), width=max(1, int(S / 60 * (1 - p) + 1)))
    for k in range(8):
        a = k * TAU / 8 + p
        r1, r2 = R * (1.05 + p), R * (1.25 + 1.4 * p)
        d.line((c + math.cos(a) * r1, c + math.sin(a) * r1, c + math.cos(a) * r2, c + math.sin(a) * r2),
               fill=(255, 255, 255, al // 2), width=1)


def ease(p: float) -> float:
    p = max(0.0, min(1.0, p))
    return 1 - (1 - p) ** 3
