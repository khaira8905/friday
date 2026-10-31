"""Themes shared by the orb and the panel (Phase 23). One accent drives both; contrast is checked (WCAG AA).

Built-in: arc (cyan on near-black), crimson (red + gold), emerald, amber, violet, ice (white + pale blue),
mono (greyscale). "custom" derives a full palette from one accent colour and nudges it until text and accent
meet AA contrast on the background.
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
}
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


def palette(name: str, custom_accent: str = "") -> dict:
    """Everything the panel and orb need for a theme."""
    t = derive(custom_accent) if name == "custom" else THEMES.get(name, THEMES["arc"])
    p = dict(BASE)
    p.update({"name": name if (name in THEMES or name == "custom") else "arc", "accent": t["accent"],
              "accent2": t["accent2"], "core": list(t["core"]),
              "accent_dim": _shift(t["accent"], light=-0.25, sat=0.7),
              "on_accent": max(("#06080b", "#ffffff"), key=lambda c: contrast(c, t["accent"]))})
    return p


def checks(p: dict) -> dict:
    """Contrast ratios that must meet WCAG AA (4.5:1 for normal text)."""
    return {"text/bg": contrast(p["text"], p["bg"]), "muted/bg": contrast(p["muted"], p["bg"]),
            "accent/bg": contrast(p["accent"], p["bg"]), "on_accent/accent": contrast(p["on_accent"], p["accent"])}
