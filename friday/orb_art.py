"""Orb frames (Phase 19): one look per state, drawn with PIL + numpy, cached as short loops.

States: idle (slow breathing glow), listening (live waveform ring), thinking (swirling gradient), speaking (pulse
rings, kicked by spoken words), approval (amber glow + count badge), browser (orbiting dot), error (brief red flash),
paused (dimmed, static). A small badge shows the mode (G Gemini, L Local, O Offline; none for Claude).
Loops are rendered once per (state, size, badge, pending) and replayed, so animating costs almost no CPU.
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

PALETTE = {  # (highlight, mid, edge)
    "idle": ((190, 205, 255), (108, 140, 255), (52, 70, 170)),
    "listening": ((200, 255, 235), (46, 200, 150), (16, 110, 80)),
    "thinking": ((230, 200, 255), (150, 110, 255), (70, 40, 170)),
    "speaking": ((200, 235, 255), (70, 170, 255), (25, 90, 190)),
    "approval": ((255, 228, 170), (245, 166, 35), (160, 100, 0)),
    "browser": ((200, 240, 255), (60, 180, 240), (20, 100, 160)),
    "error": ((255, 200, 200), (235, 70, 70), (140, 20, 20)),
    "paused": ((215, 215, 220), (140, 144, 155), (80, 82, 90)),
}
LOOP = {"idle": 36, "thinking": 30, "speaking": 20, "approval": 24, "browser": 30, "error": 12, "paused": 1}
FPS = {"idle": 12, "thinking": 30, "speaking": 30, "approval": 20, "browser": 30, "error": 30, "listening": 30,
       "paused": 0}
BADGE_COLORS = {"G": (26, 115, 232), "L": (46, 160, 67), "O": (110, 110, 120)}


def _grid(s: int):
    y, x = np.mgrid[0:s, 0:s].astype(np.float32)
    c = (s - 1) / 2
    return x - c, y - c


@lru_cache(maxsize=16)
def _sphere(state: str, s: int, r: float) -> np.ndarray:
    """RGBA float array of a softly lit sphere."""
    hi, mid, edge = (np.array(c, np.float32) for c in PALETTE[state])
    dx, dy = _grid(s)
    d = np.sqrt(dx ** 2 + dy ** 2) / r
    light = np.sqrt((dx + r * 0.35) ** 2 + (dy + r * 0.4) ** 2) / (r * 1.6)
    t = np.clip(light, 0, 1)[..., None]
    rgb = np.where(t < 0.5, hi + (mid - hi) * (t / 0.5), mid + (edge - mid) * ((t - 0.5) / 0.5))
    alpha = np.clip((1.0 - d) * r, 0, 1)        # 1-px antialiased edge
    return np.dstack([rgb, alpha * 255]).astype(np.float32)


def _glow(state: str, s: int, r: float, strength: float, spread: float = 1.35) -> np.ndarray:
    mid = np.array(PALETTE[state][1], np.float32)
    dx, dy = _grid(s)
    d = np.sqrt(dx ** 2 + dy ** 2)
    a = np.clip(1 - (d - r) / (r * (spread - 1)), 0, 1) ** 2 * (d > r * 0.9) * strength
    return np.dstack([np.broadcast_to(mid, (s, s, 3)), a * 255]).astype(np.float32)


def _over(dst: np.ndarray, src: np.ndarray) -> np.ndarray:
    sa = src[..., 3:4] / 255
    da = dst[..., 3:4] / 255
    out_a = sa + da * (1 - sa)
    rgb = (src[..., :3] * sa + dst[..., :3] * da * (1 - sa)) / np.maximum(out_a, 1e-6)
    return np.dstack([rgb, out_a * 255])


def _swirl(s: int, r: float, t: float) -> np.ndarray:
    dx, dy = _grid(s)
    ang = np.arctan2(dy, dx)
    d = np.sqrt(dx ** 2 + dy ** 2) / r
    k = (np.sin(ang * 2 + d * 3 - t * 2 * math.pi) + 1) / 2
    a1, a2 = np.array((150, 110, 255), np.float32), np.array((60, 210, 255), np.float32)
    rgb = a1 + (a2 - a1) * k[..., None]
    alpha = np.clip((1.0 - d) * r, 0, 1) * 0.55
    return np.dstack([rgb, alpha * 255])


def _img(arr: np.ndarray) -> Image.Image:
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA")


def _badges(img: Image.Image, badge: str, pending: int) -> Image.Image:
    s = img.size[0]
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=max(8, int(s * 0.16)))
    if pending:
        bx, by, br = s * 0.82, s * 0.18, s * 0.15
        d.ellipse((bx - br, by - br, bx + br, by + br), fill=(245, 166, 35, 255), outline=(20, 20, 24, 255),
                  width=max(1, s // 48))
        d.text((bx, by), str(min(pending, 9)) + ("+" if pending > 9 else ""), fill=(0, 0, 0, 255), font=font,
               anchor="mm")
    if badge:
        bx, by, bh = s * 0.5, s * 0.88, s * 0.11
        d.rounded_rectangle((bx - bh * 1.5, by - bh, bx + bh * 1.5, by + bh), radius=bh,
                            fill=BADGE_COLORS.get(badge, (26, 115, 232)) + (255,))
        d.text((bx, by), badge, fill=(255, 255, 255, 255), font=font, anchor="mm")
    return img


def frame(state: str, s: int, t: float = 0.0, badge: str = "", pending: int = 0, level: float = 0.0,
          kick: float = 0.0) -> Image.Image:
    """One frame. t in [0, 1) is the loop phase; level 0..1 (listening); kick 0..1 (speaking word pulse)."""
    state = state if state in PALETTE else "idle"
    r = s * 0.34
    canvas = np.zeros((s, s, 4), np.float32)
    wave = (math.sin(t * 2 * math.pi) + 1) / 2
    if state == "idle":
        canvas = _over(canvas, _glow(state, s, r, 0.25 + 0.35 * wave, 1.3 + 0.12 * wave))
    elif state == "approval":
        canvas = _over(canvas, _glow(state, s, r, 0.45 + 0.5 * wave, 1.42))
    elif state == "error":
        canvas = _over(canvas, _glow(state, s, r, 0.9 * (1 - t), 1.5))
    elif state in ("speaking", "browser", "thinking"):
        canvas = _over(canvas, _glow(state, s, r, 0.3, 1.3))
    canvas = _over(canvas, _sphere(state, s, r))
    if state == "thinking":
        canvas = _over(canvas, _swirl(s, r, t))
    img = _img(canvas)
    d = ImageDraw.Draw(img)
    c = s / 2
    if state == "listening":
        bars = 28
        for i in range(bars):
            a = i / bars * 2 * math.pi
            h = r * (0.12 + 0.55 * level * (0.55 + 0.45 * math.sin(i * 1.7 + t * 2 * math.pi * 3)))
            x0, y0 = c + math.cos(a) * (r * 1.08), c + math.sin(a) * (r * 1.08)
            x1, y1 = c + math.cos(a) * (r * 1.08 + h), c + math.sin(a) * (r * 1.08 + h)
            d.line((x0, y0, x1, y1), fill=(46, 220, 160, 230), width=max(2, s // 40))
    elif state == "speaking":
        for k in (0.0, 0.5):
            p = (t + k) % 1.0
            rr = r * (1.0 + 0.45 * p + 0.15 * kick)
            d.ellipse((c - rr, c - rr, c + rr, c + rr), outline=(90, 180, 255, int(200 * (1 - p))),
                      width=max(2, s // 36))
    elif state == "browser":
        a = t * 2 * math.pi
        x, y, dr = c + math.cos(a) * r * 1.25, c + math.sin(a) * r * 1.25, s * 0.06
        d.ellipse((x - dr, y - dr, x + dr, y + dr), fill=(255, 255, 255, 240))
    elif state == "paused":
        img.putalpha(img.getchannel("A").point(lambda v: int(v * 0.6)))
        w, h = s * 0.05, s * 0.16
        for off in (-w * 1.4, w * 1.4):
            d.rounded_rectangle((c + off - w / 2, c - h, c + off + w / 2, c + h), radius=w / 2,
                                fill=(255, 255, 255, 200))
    if s >= 48:
        img = img.filter(ImageFilter.SMOOTH) if state == "thinking" else img
    return _badges(img, badge, pending)


@lru_cache(maxsize=24)
def loop(state: str, s: int, badge: str = "", pending: int = 0) -> tuple[Image.Image, ...]:
    """The cached frames of a looping state (listening and speaking are drawn live instead)."""
    n = LOOP.get(state, 1)
    return tuple(frame(state, s, i / n, badge, pending) for i in range(n))
