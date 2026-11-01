"""Orb frames (Phase 22, redesigned in Phase 28): an original sci-fi core, a lit spiked sphere with plasma tendrils
inside, light glints on its spikes, layered particle shells on tilted orbits, a heat-shimmer halo and thin HUD rings
with ticks and segmented arcs. Drawn procedurally with numpy + Pillow at 2x and downsampled; whole loops are rendered
once per (theme, editor settings, size, state) and cached as PNG strips in %LOCALAPPDATA%\\Friday\\orb-cache.

One-shot sequences (played once by the orb, not looped): "boot" when Friday starts, "wake" (burst + rings assembling)
when it starts listening, "shutdown" on quit.
"""
from __future__ import annotations

import math
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from friday import orb_fx, themes
from friday.orb_look import Look

VERSION = 3
LOOP = {"idle": 48, "listening": 24, "thinking": 36, "speaking": 20, "approval": 24, "browser": 36, "error": 12,
        "paused": 1, "boot": 30, "wake": 14, "shutdown": 16}
ONESHOT = ("boot", "wake", "shutdown")
FPS = {"idle": 12, "listening": 30, "thinking": 30, "speaking": 30, "approval": 20, "browser": 30, "error": 30,
       "paused": 0, "boot": 30, "wake": 30, "shutdown": 30}
BADGE_COLORS = {"G": (26, 115, 232), "L": (46, 160, 67), "O": (110, 110, 120)}
STATE_OVERRIDE = {"approval": ("#fff1d6", "#ffb02e", "#4a2a02"), "error": ("#ffd6d6", "#ff4b4b", "#4a0606")}
_theme = {"name": themes.DEFAULT, "accent": "", "accent2": "", "accent3": ""}
_look = {"v": Look()}
CUSTOM: dict = {}             # the user's saved full themes, by key (set by orb_control.look)
_cache_dir: Path | None = None
_lock = threading.Lock()
PALETTE = themes.THEMES      # (kept for older callers)


def set_theme(name: str, accent: str = "", accent2: str = "", accent3: str = "") -> None:
    _theme.update(name=name, accent=accent, accent2=accent2, accent3=accent3)


def set_look(look: Look) -> None:
    _look["v"] = look


def set_cache_dir(path: Path | None) -> None:
    global _cache_dir
    _cache_dir = Path(path) if path else None


def _pal() -> dict:
    return themes.palette(_theme["name"], _theme["accent"], _theme["accent2"], _theme["accent3"], custom=CUSTOM)


def _colors(state: str, p: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray, tuple]:
    own = _look["v"].state_colors.get(state)
    if own:
        hi, mid, edge = themes.derive(own)["core"]
        ring = themes.rgb(themes.derive(own)["accent"])
    else:
        hi, mid, edge = STATE_OVERRIDE.get(state, p["core"])
        ring = themes.rgb(STATE_OVERRIDE.get(state, (None, p["accent"]))[1])
    return (np.array(themes.rgb(hi), np.float32), np.array(themes.rgb(mid), np.float32),
            np.array(themes.rgb(edge), np.float32), ring)


@lru_cache(maxsize=2)
def _spikes(n: int = 46) -> np.ndarray:
    i = np.arange(n) + 0.5
    phi = np.arccos(1 - 2 * i / n)
    th = math.pi * (1 + 5 ** 0.5) * i
    return np.stack([np.cos(th) * np.sin(phi), np.sin(th) * np.sin(phi), np.cos(phi)], 1).astype(np.float32)


def _rotate(v: np.ndarray, ay: float, ax: float = 0.35) -> np.ndarray:
    cy, sy, cx, sx = math.cos(ay), math.sin(ay), math.cos(ax), math.sin(ax)
    x, y, z = v[:, 0] * cy + v[:, 2] * sy, v[:, 1], -v[:, 0] * sy + v[:, 2] * cy
    return np.stack([x, y * cx - z * sx, y * sx + z * cx], 1)


def _params(state: str, t: float) -> dict:
    w = math.sin(t * 2 * math.pi)
    p = {"rot": t * 2 * math.pi, "glow": 0.55 + 0.25 * w, "spike": 0.22, "ring": t * 360, "ring_r": 1.0, "dim": 1.0,
         "ripple": 0.0, "hue": 0.0, "particles": 1.0, "comet": None, "glitch": 0.0, "energy": 0.7, "scale": 1.0,
         "assemble": 1.0, "burst": None, "alpha": 1.0}
    if state == "listening":
        p.update(ripple=0.10, ring_r=0.9, energy=1.0)
    elif state == "thinking":
        p.update(rot=t * 4 * math.pi, ring=t * 720, particles=1.6, hue=0.08 * w, glow=0.75, energy=1.2)
    elif state == "speaking":
        p.update(glow=0.6 + 0.35 * max(0.0, w), spike=0.22 + 0.10 * max(0.0, w), energy=0.9 + 0.4 * max(0.0, w))
    elif state == "approval":
        p.update(glow=0.6 + 0.4 * w, energy=0.8)
    elif state == "browser":
        p.update(comet=t * 2 * math.pi, ring=t * 720, glow=0.35, rot=t * 2 * math.pi)
    elif state == "error":
        p.update(glitch=1.0 - t, glow=0.9, energy=1.4)
    elif state == "paused":
        p.update(rot=0.6, glow=0.25, dim=0.55, ring=30, particles=0.4, energy=0.2)
    elif state == "boot":       # t runs 0..1 once: core grows, spikes extend, rings assemble, particles fade in
        e = orb_fx.ease(t * 1.4)
        p.update(scale=0.15 + 0.85 * e, spike=0.22 * orb_fx.ease(t * 1.8 - 0.4), assemble=orb_fx.ease(t * 1.6 - 0.5),
                 particles=max(0.0, t * 2 - 1), glow=0.3 + 0.9 * e * (1 - t) + 0.4 * t, burst=t if t > 0.55 else None)
    elif state == "wake":
        p.update(assemble=orb_fx.ease(t * 1.5), burst=t, glow=1.0 - 0.4 * t, energy=1.4 - 0.4 * t, ripple=0.08)
    elif state == "shutdown":   # rings collapse, the core shrinks to a bright point and fades
        p.update(scale=max(0.05, 1 - orb_fx.ease(t)), assemble=1 - orb_fx.ease(t * 1.3), particles=max(0.0, 1 - t * 2),
                 glow=0.6 + 0.8 * t, alpha=1.0 if t < 0.8 else (1 - t) * 5, spike=0.22 * (1 - t))
    return p


def _render(state: str, s: int, t: float, level: float = 0.0) -> Image.Image:
    lk, pal = _look["v"], _pal()
    style = pal["style"]
    S = s * 2
    c = S / 2
    p = _params(state, t)
    R = S * 0.24 * p["scale"]
    hi, mid, edge, ring = _colors(state, pal)
    inten = lk.intensity
    img = orb_fx.shimmer_halo(S, max(R, 1), tuple(mid), p["glow"] * lk.glow * style["glow"], t, 0.5 + inten * 0.5)
    d = ImageDraw.Draw(img)
    pcolors = [tuple(int(v) for v in hi), tuple(int(v) for v in mid)] + [themes.rgb(x) for x in style["extra"]]
    orb_fx.particles(d, S, max(R, S * 0.24 * 0.6), t, style["particles"], pcolors, lk.density * p["particles"],
                     holo=bool(style.get("holo")))
    v = _rotate(_spikes(), p["rot"])
    idx = np.arange(len(v))
    length = (p["spike"] * lk.spike + p["ripple"] * (0.5 + 0.5 * np.sin(idx * 1.7 + t * 2 * math.pi * 3))
              + 0.08 * level) * (0.6 + 0.4 * inten)
    tips = []

    def spikes(front: bool):
        for k in np.argsort(v[:, 2]):
            vx, vy, vz = v[k]
            if (vz >= 0) != front:
                continue
            L = R * (1 + length[k])
            bx, by, tx, ty = c + vx * R * 0.92, c + vy * R * 0.92, c + vx * L, c + vy * L
            light = max(0.0, float(-vx * 0.6 - vy * 0.6 + vz * 0.5))
            shade = 0.45 + 0.55 * max(0.0, float(vz)) + 0.35 * light
            col = tuple(int(min(255, ch * shade * p["dim"])) for ch in (mid if front else edge))
            d.line((bx, by, tx, ty), fill=col + (230 if front else 150,), width=max(2, S // 70))
            r2 = S / 85 * (1.3 if front else 1.0)
            d.ellipse((tx - r2, ty - r2, tx + r2, ty + r2), fill=tuple(int(min(255, ch * shade * 1.15 * p["dim"]))
                                                                      for ch in hi) + (240 if front else 140,))
            if front:
                tips.append((light, tx, ty))
    spikes(False)
    y, x = np.mgrid[0:S, 0:S].astype(np.float32) - c
    dist = np.sqrt(x * x + y * y)
    nx, ny = x / max(R, 1), y / max(R, 1)
    nz = np.sqrt(np.clip(1 - nx * nx - ny * ny, 0, 1))
    diffuse = np.clip(-0.5 * nx - 0.6 * ny + 0.62 * nz, 0, 1)
    rim = (1 - nz) ** 3
    col = edge + (mid - edge) * diffuse[..., None] + (hi - mid) * (diffuse[..., None] ** 6) + mid * rim[..., None] * 0.7
    if p["hue"]:
        col = col[..., [1, 2, 0]] * abs(p["hue"]) * 4 + col * (1 - abs(p["hue"]) * 4)
    col = np.clip(col * p["dim"], 0, 255)
    alpha = np.clip((R - dist) * 1.5, 0, 1) * 255
    img = Image.alpha_composite(img, Image.fromarray(np.dstack([col, alpha]).astype(np.uint8), "RGBA"))
    if R > S * 0.05 and p["energy"] > 0:
        img = Image.alpha_composite(img, orb_fx.tendrils(S, R, themes.rgb(style["tendril"]), t, 4,
                                                         p["energy"] * (0.5 + 0.5 * inten) * p["dim"]))
    d = ImageDraw.Draw(img)
    spikes(True)
    _rings(d, S, c, S * 0.24, p, tuple(int(ch * p["dim"]) for ch in ring), lk.rings, t, hi)
    over = Image.new("RGBA", (S, S), (0, 0, 0, 0))       # glints/burst blend on top (ImageDraw would overwrite alpha)
    od = ImageDraw.Draw(over)
    for light, tx, ty in sorted(tips, reverse=True)[:2]:           # light catching the two best-lit tips
        orb_fx.glint(od, tx, ty, S / 14 * (0.6 + 0.6 * light), alpha=min(1.0, 0.5 + light) * p["dim"])
    if p["burst"] is not None:
        orb_fx.burst(od, S, S * 0.24, p["burst"], tuple(int(v) for v in hi))
    img = Image.alpha_composite(img, over)
    if p["glitch"] > 0:
        arr = np.array(img)
        rng = np.random.default_rng(int(t * 1000))
        for _ in range(4):
            y0 = int(rng.integers(0, S - 8))
            arr[y0:y0 + 6] = np.roll(arr[y0:y0 + 6], int(rng.integers(-S // 12, S // 12)), axis=1)
        img = Image.fromarray(arr, "RGBA")
    if p["alpha"] < 1:
        a = img.getchannel("A").point(lambda v: int(v * max(0.0, p["alpha"])))
        img.putalpha(a)
    return img.resize((s, s), Image.LANCZOS)


def _rings(d, S, c, R, p, rc, count, t, hi) -> None:
    """HUD rings; while assembling (boot/wake) their segments fly in from further out and close up."""
    asm = p["assemble"]
    # speeds are whole symmetric turns per loop (6 segments: 1.5 turns = 9 x 60 deg; 3 segments: 2/3 turn) -> no seam
    specs = ((R * 1.62, 1, 0, 1.0), (R * 1.82, 2, 6, -1.5), (R * 2.0, 1, 3, 2 / 3))[:count]
    for k, (rr, wdt, segs, speed) in enumerate(specs):
        rr *= (p["ring_r"] if k < 2 else 1) * (1 + (1 - asm) * 0.5)
        box = (c - rr, c - rr, c + rr, c + rr)
        a0 = p["ring"] * speed + (1 - asm) * 90 * (1 if k % 2 else -1)
        al = int(170 * asm)
        if segs:
            for j in range(segs):
                start = a0 + j * 360 / segs
                d.arc(box, start, start + 360 / segs * 0.62 * max(0.15, asm), fill=rc + (al,),
                      width=max(1, wdt * S // 140))
        else:
            d.ellipse(box, outline=rc + (int(90 * asm),), width=1)
            for j in range(0, 360, 15):
                a = math.radians(j + a0)
                r1, r2 = rr - S / (60 if j % 45 else 34), rr
                d.line((c + math.cos(a) * r1, c + math.sin(a) * r1, c + math.cos(a) * r2, c + math.sin(a) * r2),
                       fill=rc + (int((150 if j % 45 == 0 else 80) * asm),), width=1)
    if count >= 3:
        for j in range(3):   # small rotating glyphs on the outer ring
            a = math.radians(-p["ring"] * 4 / 3 + j * 120)
            gx, gy, g = c + math.cos(a) * R * 2.0, c + math.sin(a) * R * 2.0, S / 70
            d.polygon([(gx, gy - g), (gx + g, gy), (gx, gy + g), (gx - g, gy)], fill=rc + (int(200 * asm),))
    if p["comet"] is not None:   # a comet with a lit trail arc running along the middle ring
        rr = R * 1.82
        box = (c - rr, c - rr, c + rr, c + rr)
        head = math.degrees(p["comet"])
        d.arc(box, head - 120, head, fill=rc + (230,), width=max(2, S // 50))
        for j in range(14):
            a = p["comet"] - j * 0.07
            px, py, g = c + math.cos(a) * rr, c + math.sin(a) * rr, S / 34 * (1 - j / 15)
            d.ellipse((px - g, py - g, px + g, py + g), fill=(255, 255, 255, int(255 * (1 - j / 14))))


def _badges(img: Image.Image, badge: str, pending: int) -> Image.Image:
    if not badge and not pending:
        return img
    img = img.copy()
    s = img.size[0]
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=max(8, int(s * 0.15)))
    if pending:
        bx, by, br = s * 0.84, s * 0.16, s * 0.13
        d.ellipse((bx - br, by - br, bx + br, by + br), fill=(255, 176, 46, 255), outline=(10, 10, 12, 255),
                  width=max(1, s // 48))
        d.text((bx, by), str(min(pending, 9)) + ("+" if pending > 9 else ""), fill=(0, 0, 0, 255), font=font,
               anchor="mm")
    if badge:
        bx, by, bh = s * 0.5, s * 0.9, s * 0.09
        d.rectangle((bx - bh * 1.6, by - bh, bx + bh * 1.6, by + bh), fill=BADGE_COLORS.get(badge, (26, 115, 232)) + (255,))
        d.text((bx, by), badge, fill=(255, 255, 255, 255), font=font, anchor="mm")
    return img


def frame(state: str, s: int, t: float = 0.0, badge: str = "", pending: int = 0, level: float = 0.0,
          kick: float = 0.0) -> Image.Image:
    state = state if state in LOOP else "idle"
    return _badges(_render(state, s, t, level + kick * 0.5), badge, pending)


def _key(state: str, s: int) -> str:
    p = _pal()                # the colours themselves are in the key, so editing a saved theme re-renders it
    acc = "".join(x.lstrip("#") for x in [p["accent"]] + list(p["core"]))
    return f"v{VERSION}-{_theme['name']}-{acc}-{_look['v'].render_key()}-{s}-{state}"


@lru_cache(maxsize=24)
def _base_loop(key: str, state: str, s: int) -> tuple[Image.Image, ...]:
    n = LOOP.get(state, 1)
    path = _cache_dir / f"{key}.png" if _cache_dir else None
    if path and path.exists():
        try:
            strip = Image.open(path).convert("RGBA")
            if strip.size == (s * n, s):
                return tuple(strip.crop((i * s, 0, (i + 1) * s, s)) for i in range(n))
        except OSError:
            pass
    step = (n - 1) if state in ONESHOT else n       # one-shots end exactly at t = 1
    frames = tuple(_render(state, s, i / max(1, step)) for i in range(n))
    if path:
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            strip = Image.new("RGBA", (s * n, s))
            for i, f in enumerate(frames):
                strip.paste(f, (i * s, 0))
            strip.save(path, optimize=True)
    return frames


def loop(state: str, s: int, badge: str = "", pending: int = 0) -> tuple[Image.Image, ...]:
    state = state if state in LOOP else "idle"
    base = _base_loop(_key(state, s), state, s)
    return base if not badge and not pending else tuple(_badges(f, badge, pending) for f in base)


def warm(s: int, states=tuple(LOOP)) -> None:
    """Pre-render (or load from the disk cache) every state's loop, e.g. on a background thread at startup."""
    for st in states:
        _base_loop(_key(st, s), st, s)
