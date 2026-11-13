"""Themes shared by the orb and the panel (Phase 23). One accent drives both; contrast is checked (WCAG AA).

Built-in: solar (default, gold + white), magma, toxic, nebula, arctic, bloodmoon, holo (rainbow shimmer),
monochrome (Phase 28) and the older arc, crimson, emerald, amber, violet, ice, mono. Each Phase 28 theme also sets the
orb's particle style, glow strength and tendril colours. "custom" takes up to three colours and nudges them until text
and accent meet AA contrast on the background.
"""
from __future__ import annotations

import colorsys
import re

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
THEMES = {
    "arc":     {"accent": "#38d6ff", "accent2": "#7cf5ff", "core": ("#d9fbff", "#38d6ff", "#06374a")},
    "crimson": {"accent": "#ff4a5a", "accent2": "#ffc14d", "core": ("#ffe1c4", "#ff4a5a", "#4a0b14")},
    "emerald": {"accent": "#2ee59d", "accent2": "#b7ff6a", "core": ("#dcffef", "#2ee59d", "#053a28")},
    "amber":   {"accent": "#ffb02e", "accent2": "#ffe08a", "core": ("#fff2d6", "#ffb02e", "#4a2a02")},
    "violet":  {"accent": "#b98cff", "accent2": "#ff8cf0", "core": ("#f1e6ff", "#b98cff", "#2a124d")},
    "ice":     {"accent": "#bfe6ff", "accent2": "#ffffff", "core": ("#ffffff", "#bfe6ff", "#23405a")},
    "mono":    {"accent": "#d6d6d6", "accent2": "#ffffff", "core": ("#ffffff", "#bdbdbd", "#2a2a2a")},
    # Phase 28: each theme also sets its particles, glow, tendril colours and (holo) a rainbow shimmer.
    "solar":      {"accent": "#ffc23d", "accent2": "#fff4c2", "core": ("#fffbea", "#ffc23d", "#4a2c00"),
                   "style": {"particles": "sparks", "glow": 1.25, "tendril": "#fff7d6", "extra": ["#ffffff"]}},
    "magma":      {"accent": "#ff6a1a", "accent2": "#ff3b2d", "core": ("#ffe0b0", "#ff5a1a", "#3a0600"),
                   "style": {"particles": "embers", "glow": 1.35, "tendril": "#ffd27a", "extra": ["#ff2d2d"]}},
    "toxic":      {"accent": "#9dff2e", "accent2": "#e8ff7a", "core": ("#f2ffd0", "#8cff1a", "#0b2a00"),
                   "style": {"particles": "bubbles", "glow": 1.0, "tendril": "#e4ff9e", "extra": ["#32ff7a"]}},
    "nebula":     {"accent": "#ff6fd8", "accent2": "#3ee8d8", "core": ("#ffe3fa", "#c86bff", "#1a0b3a"),
                   "style": {"particles": "dust", "glow": 1.15, "tendril": "#7ff6ff", "extra": ["#9a5bff", "#3ee8d8"]}},
    "arctic":     {"accent": "#a6ecff", "accent2": "#ffffff", "core": ("#ffffff", "#9fe8ff", "#0f2f45"),
                   "style": {"particles": "snow", "glow": 0.9, "tendril": "#ffffff", "extra": ["#d8f6ff"]}},
    "bloodmoon":  {"accent": "#ff4050", "accent2": "#ff9a6b", "core": ("#ffd0c4", "#d0142a", "#1e0004"),
                   "style": {"particles": "embers", "glow": 1.05, "tendril": "#ffb39a", "extra": ["#7a0010"]}},
    "holo":       {"accent": "#c9a8ff", "accent2": "#7ff6ff", "core": ("#ffffff", "#c9a8ff", "#1c1630"),
                   "style": {"particles": "shards", "glow": 1.1, "tendril": "#ffffff", "holo": True,
                             "extra": ["#ff8ad8", "#7ff6ff", "#ffe27a"]}},
    "monochrome": {"accent": "#e0e0e0", "accent2": "#ffffff", "core": ("#ffffff", "#c8c8c8", "#1e1e1e"),
                   "style": {"particles": "dust", "glow": 0.8, "tendril": "#ffffff", "extra": []}},
}
DEFAULT = "solar"
DEFAULT_STYLE = {"particles": "dust", "glow": 1.0, "tendril": "#ffffff", "extra": [], "holo": False}
LABELS = {"solar": "Solar", "magma": "Magma", "toxic": "Toxic", "nebula": "Nebula", "arctic": "Arctic",
          "bloodmoon": "Blood Moon", "holo": "Holo", "monochrome": "Monochrome", "arc": "Arc Blue", "crimson": "Crimson",
          "emerald": "Emerald", "amber": "Amber", "violet": "Violet", "ice": "Ice", "mono": "Mono", "custom": "Custom"}
BASE = {"bg": "#07090c", "panel": "#0c1015", "line": "#1d2630", "text": "#e6edf3", "muted": "#8b98a5",
        "ok": "#3fd68a", "warn": "#ffb02e", "bad": "#ff5c5c"}


def rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def hexc(c) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(v)))) for v in c[:3])


def luminance(h: str) -> float:
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _shift(h: str, light: float = 0.0, sat: float = 1.0, hue: float = 0.0) -> str:
    r, g, b = (v / 255 for v in rgb(h))
    hh, ll, ss = colorsys.rgb_to_hls(r, g, b)
    ll = max(0.0, min(1.0, ll + light))
    ss = max(0.0, min(1.0, ss * sat))
    return hexc(tuple(v * 255 for v in colorsys.hls_to_rgb((hh + hue) % 1, ll, ss)))


def derive(accent: str) -> dict:
    """A full theme from one accent: lightened until it reads on the dark background (>= 4.5:1)."""
    if not HEX.match(accent or ""):
        accent = THEMES["arc"]["accent"]
    a = accent
    for _ in range(20):
        if contrast(a, BASE["bg"]) >= 4.5:
            break
        a = _shift(a, light=0.04)
    return {"accent": a, "accent2": _shift(a, light=0.12, hue=0.06),
            "core": (_shift(a, light=0.35, sat=0.6), a, _shift(a, light=-0.38))}


def full_palette(t: dict) -> dict:
    """Palette for a Phase 33 full theme (every token set; light or dark)."""
    tk = t["tokens"]
    on = max(("#06080b", "#ffffff"), key=lambda c: contrast(c, tk["accent"]))
    return {"bg": tk["bg"], "panel": tk["surface"], "surface": tk["surface"], "line": tk["line"], "text": tk["text"],
            "muted": tk["muted"], "ok": tk["ok"], "warn": tk["warn"], "bad": tk["bad"], "accent": tk["accent"],
            "accent2": tk["glow"], "glow": tk["glow"], "accent3": t.get("accent3") or tk["glow"], "mode": t.get("mode", "dark"), "core": list(t["orb"]["core"]),
            "style": {**DEFAULT_STYLE, "particles": t["orb"].get("particles", "dust"), "tendril": t["orb"]["core"][0]},
            "accent_dim": _shift(tk["accent"], light=-0.2 if t.get("mode") != "light" else 0.25, sat=0.7),
            "on_accent": on}


def palette(name: str, custom_accent: str = "", accent2: str = "", accent3: str = "", custom: dict | None = None) -> dict:
    """Everything the panel and orb need for a theme. Custom takes up to three colours; `custom` holds the user's
    saved full themes (design editor); the Phase 33 light/dark themes set every token."""
    from friday import design
    if custom and name in custom:
        return {**full_palette(custom[name]), "name": name}
    if name in design.FULL:
        return {**full_palette(design.FULL[name]), "name": name}
    if name == "custom":
        t = derive(custom_accent)
        extra = [derive(c)["accent"] for c in (accent2, accent3) if HEX.match(c or "")]
        if extra:
            t["accent2"] = extra[0]
        t["style"] = {"particles": "sparks", "glow": 1.1, "tendril": t["core"][0], "extra": extra}
    else:
        t = THEMES.get(name, THEMES[DEFAULT])
    p = dict(BASE)
    style = {**DEFAULT_STYLE, **(t.get("style") or {})}
    p.update({"name": name if (name in THEMES or name == "custom") else DEFAULT, "accent": t["accent"],
              "style": style,
              "accent2": t["accent2"], "core": list(t["core"]),
              "accent_dim": _shift(t["accent"], light=-0.25, sat=0.7),
              "on_accent": max(("#06080b", "#ffffff"), key=lambda c: contrast(c, t["accent"]))})
    p.setdefault("surface", p["panel"])
    p.setdefault("glow", p["accent"])
    p.setdefault("accent3", p["accent2"])
    p.setdefault("mode", "dark")
    return p


def checks(p: dict) -> dict:
    """Contrast ratios that must meet WCAG AA (4.5:1 for normal text)."""
    return {"text/bg": contrast(p["text"], p["bg"]), "muted/bg": contrast(p["muted"], p["bg"]),
            "accent/bg": contrast(p["accent"], p["bg"]), "on_accent/accent": contrast(p["on_accent"], p["accent"])}
